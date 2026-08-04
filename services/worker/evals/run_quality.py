"""Blind translation-quality scoring, grounded in the project's own corpus.

Why this exists: picking a model from a public leaderboard would have selected
google/gemini-3.6-flash, which scores 1.57/5 on this project's actual text.
Automating model choice has to be grounded in the corpus, so this script
scores candidate translations of real segments without ever telling the judge
which model produced which candidate.

Deliberately NOT part of the normal test suite: it hits the network, pays for
tokens, and depends on third parties. Run it on purpose:

    python -m services.worker.evals.run_quality \
        --pair el_en \
        --models qwen/qwen3.7-plus openai/gpt-5.6-terra \
        --judge qwen/qwen3.7-plus

Output: per-model mean adequacy and fluency over the dataset.
"""

import argparse
import json
import random
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from services.shared.constants import MAX_TRANSLATION_WORKERS
from services.shared.models import QA_JUDGE_MODEL
from services.worker.router.clients.openrouter import OpenRouterClient
from services.worker.router.prompts import build_translation_prompt

DATASETS = Path(__file__).resolve().parent / "datasets"

_JUDGE_SYSTEM = (
    "You are a strict, impartial translation judge. Rate ADEQUACY (how much of "
    "the source meaning is preserved) and FLUENCY (how natural the target "
    "reads) on a 1-5 scale. You are told which letter is which candidate only "
    "after scoring, so judge purely on quality. Reply with JSON only."
)


def _split_pair(pair: str) -> tuple[str, str]:
    """Parse a dataset name like "el_zh" into (source, target).

    This used to be inferred with `"el" if pair.startswith("el") else "ar"`,
    which silently mislabels every pair outside the two it was written for -
    "el_zh" would have been translated as Greek->English. Parsing the name is
    what lets a new language pair be evaluated without editing this file.
    """
    parts = pair.split("_")
    if len(parts) != 2 or not all(parts):
        raise SystemExit(f"--pair must look like 'el_zh', got {pair!r}")
    return parts[0], parts[1]


def _load_pairs(pair: str, limit: int | None) -> list[dict]:
    path = DATASETS / f"{pair}_quality.jsonl"
    pairs = []
    with path.open(encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if line:
                pairs.append(json.loads(line))
    return pairs[:limit] if limit else pairs


def _candidate_label(candidates: list[str], index: int) -> str:
    return chr(ord("A") + index)


def _score_batch(
    client: OpenRouterClient,
    judge_model: str,
    source: str,
    target_lang: str,
    candidates: list[str],
) -> list[float]:
    """Score candidates blindly, returning (adequacy, fluency) per candidate."""
    letters = [_candidate_label(candidates, i) for i in range(len(candidates))]
    block = "\n".join(f"Candidate {letter}: {text}" for letter, text in zip(letters, candidates))
    prompt = (
        f"Source ({target_lang} target):\n{source}\n\n{block}\n\n"
        "Reply as JSON: [{\"candidate\": \"A\", \"adequacy\": 1-5, "
        "\"fluency\": 1-5}, ...]"
    )
    response = client.translate(
        model=judge_model,
        system_prompt=_JUDGE_SYSTEM,
        user_prompt=prompt,
    )
    try:
        parsed = json.loads(response.text)
    except json.JSONDecodeError:
        raise RuntimeError(f"Judge returned non-JSON: {response.text[:200]!r}")

    scores: list[tuple[float, float]] = [(0.0, 0.0)] * len(candidates)
    for row in parsed:
        idx = letters.index(row["candidate"])
        scores[idx] = (float(row["adequacy"]), float(row["fluency"]))
    return scores


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pair", required=True, help="e.g. el_en")
    parser.add_argument("--models", nargs="+", required=True, help="models under test")
    parser.add_argument("--judge", default=QA_JUDGE_MODEL, help="blind judge model")
    parser.add_argument("--top", type=int, default=None, help="limit to N sources")
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument(
        "--workers",
        type=int,
        default=MAX_TRANSLATION_WORKERS,
        help="cases scored concurrently",
    )
    args = parser.parse_args()

    source_lang, target_lang = _split_pair(args.pair)
    pairs = _load_pairs(args.pair, args.top)
    if not pairs:
        raise SystemExit(f"No cases in {args.pair}_quality.jsonl")

    client = OpenRouterClient()

    def score_case(index: int, case: dict) -> list[tuple[str, tuple[float, float]]]:
        """Translate one source with every candidate, then judge them blind."""
        source = case["source"]
        candidates = []
        for model in args.models:
            system, user = build_translation_prompt(
                source,
                source_lang,
                target_lang,
                context={"genre": "general", "tone": "neutral"},
            )
            response = client.translate(
                model=model,
                system_prompt=system,
                user_prompt=user,
            )
            candidates.append(response.text)

        # Seeded per case rather than from one shared generator: with cases in
        # flight concurrently, a shared rng would hand out shuffles in
        # completion order and the run would stop being reproducible.
        order = list(range(len(candidates)))
        random.Random(args.seed + index).shuffle(order)
        scored = _score_batch(
            client, args.judge, source, target_lang, [candidates[i] for i in order]
        )
        return [
            (args.models[original_idx], pair)
            for original_idx, pair in zip(order, scored)
        ]

    # model -> list of (adequacy, fluency)
    scores: dict[str, list[tuple[float, float]]] = defaultdict(list)

    # Every case is (len(models) + 1) sequential network round trips, and real
    # corpus segments are long. Run sequentially, a 50-case 4-model run does
    # not finish inside a sensible timeout. Bounded the same way the worker
    # bounds translation, so an eval cannot exhaust the provider's rate limit.
    done = 0
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        futures = {
            pool.submit(score_case, i, case): i for i, case in enumerate(pairs)
        }
        for future in as_completed(futures):
            for model, pair in future.result():
                scores[model].append(pair)
            done += 1
            if done % 5 == 0 or done == len(pairs):
                print(f"scored {done}/{len(pairs)}", flush=True)

    print("\nmodel\tmean adequacy\tmean fluency\t#cases")
    for model in args.models:
        rows = scores.get(model, [])
        if not rows:
            continue
        mean_adeq = sum(r[0] for r in rows) / len(rows)
        mean_flu = sum(r[1] for r in rows) / len(rows)
        print(f"{model}\t{mean_adeq:.2f}\t{mean_flu:.2f}\t{len(rows)}")


if __name__ == "__main__":
    main()
