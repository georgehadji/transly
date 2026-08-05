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
) -> list[tuple[float, float] | None]:
    """Score candidates blindly, returning (adequacy, fluency) per candidate.

    An entry is None when the judge did not return a usable verdict for that
    candidate - malformed JSON, a missing field, an unrecognised candidate
    letter. This used to raise, which killed the whole run: on a 50-case en_mi
    run, one bad row from the judge at case 31 discarded the 20 cases still in
    flight, along with the network spend already paid for them. A candidate
    the judge could not score is a result in the same sense a model that
    cannot translate is - score_case already treats that case the same way,
    this makes the judge side of the harness consistent with it.
    """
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
        return [None] * len(candidates)

    scores: list[tuple[float, float] | None] = [None] * len(candidates)
    for row in parsed:
        try:
            idx = letters.index(row["candidate"])
            scores[idx] = (float(row["adequacy"]), float(row["fluency"]))
        except (KeyError, ValueError, TypeError):
            continue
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

    def score_case(index: int, case: dict) -> tuple[list, list[str]]:
        """Translate one source with every candidate, then judge them blind.

        Returns (scores, failed_models). A candidate that errors is reported
        rather than raised: a model that cannot answer is itself a result, and
        one unusable candidate must not discard the other models' work for
        this case. deepseek-v4-flash-0731 is exactly this - it returns empty
        completions with finish_reason='length' on real segments.
        """
        source = case["source"]
        candidates: list[str] = []
        answered: list[str] = []
        failed: list[str] = []
        for model in args.models:
            system, user = build_translation_prompt(
                source,
                source_lang,
                target_lang,
                context={"genre": "general", "tone": "neutral"},
            )
            try:
                response = client.translate(
                    model=model,
                    system_prompt=system,
                    user_prompt=user,
                )
            except Exception:
                failed.append(model)
                continue
            candidates.append(response.text)
            answered.append(model)

        if not candidates:
            return [], failed

        # Seeded per case rather than from one shared generator: with cases in
        # flight concurrently, a shared rng would hand out shuffles in
        # completion order and the run would stop being reproducible.
        order = list(range(len(candidates)))
        random.Random(args.seed + index).shuffle(order)
        scored = _score_batch(
            client, args.judge, source, target_lang, [candidates[i] for i in order]
        )
        case_scores = []
        for original_idx, pair in zip(order, scored):
            model = answered[original_idx]
            if pair is None:
                failed.append(model)
            else:
                case_scores.append((model, pair))
        return case_scores, failed

    # model -> list of (adequacy, fluency)
    scores: dict[str, list[tuple[float, float]]] = defaultdict(list)

    # Every case is (len(models) + 1) sequential network round trips, and real
    # corpus segments are long. Run sequentially, a 50-case 4-model run does
    # not finish inside a sensible timeout. Bounded the same way the worker
    # bounds translation, so an eval cannot exhaust the provider's rate limit.
    failures: dict[str, int] = defaultdict(int)
    done = 0
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        futures = {
            pool.submit(score_case, i, case): i for i, case in enumerate(pairs)
        }
        for future in as_completed(futures):
            case_scores, failed = future.result()
            for model, pair in case_scores:
                scores[model].append(pair)
            for model in failed:
                failures[model] += 1
            done += 1
            if done % 5 == 0 or done == len(pairs):
                print(f"scored {done}/{len(pairs)}", flush=True)

    print("\nmodel\tmean adequacy\tmean fluency\t#cases\tfailed")
    for model in args.models:
        rows = scores.get(model, [])
        failed = failures.get(model, 0)
        if not rows:
            print(f"{model}\t-\t-\t0\t{failed}")
            continue
        mean_adeq = sum(r[0] for r in rows) / len(rows)
        mean_flu = sum(r[1] for r in rows) / len(rows)
        print(f"{model}\t{mean_adeq:.2f}\t{mean_flu:.2f}\t{len(rows)}\t{failed}")

    # A model that silently drops requests is unusable regardless of how well
    # its surviving answers score, so the failure column must never be read as
    # an afterthought.
    for model, count in sorted(failures.items()):
        print(f"\n!! {model} failed {count}/{len(pairs)} requests", flush=True)


if __name__ == "__main__":
    main()
