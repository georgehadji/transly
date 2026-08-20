"""QA judge-model evaluation: false-positive and true-positive rates.

The hallucination and fluency agents only earn their cost if their verdicts
are trustworthy. gpt-4o-mini produced 8 false positives out of 12 on a
hand-labelled set, which would have escalated (A2) nearly every Arabic segment.
This script re-runs that measurement for any judge model, over the committed
labelled datasets.

Deliberately NOT part of the normal test suite: it hits the network and pays
for tokens. Run it on purpose:

    python -m services.worker.evals.run_qa \
        --judge-models qwen/qwen3.7-plus openai/gpt-4o-mini

Output: confusion-matrix counts per judge model for each labelled dataset.
"""

import argparse
import json
from pathlib import Path

from services.worker.agents.fluency import FluencyAgent
from services.worker.agents.hallucination import HallucinationAgent
from services.worker.router.clients.openrouter import OpenRouterClient

DATASETS = Path(__file__).resolve().parent / "datasets"


def _load(name: str) -> list[dict]:
    path = DATASETS / f"{name}.jsonl"
    rows = []
    with path.open(encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows


def _run_hallucination(rows: list[dict], client: OpenRouterClient, model: str) -> dict:
    agent = HallucinationAgent(client=client, model=model)
    tp = fp = tn = fn = 0
    for row in rows:
        flags = agent.check(
            row["source"], row["target"], source_lang="ar", target_lang="el"
        )
        flagged = any(f.severity == "error" for f in flags)
        expected = row["label"] == "YES"
        if flagged and expected:
            tp += 1
        elif flagged and not expected:
            fp += 1
        elif not flagged and not expected:
            tn += 1
        else:
            fn += 1
    return {
        "true_positive": tp,
        "false_positive": fp,
        "true_negative": tn,
        "false_negative": fn,
    }


def _run_fluency(rows: list[dict], client: OpenRouterClient, model: str) -> dict:
    agent = FluencyAgent(client=client, model=model)
    tp = fp = tn = fn = 0
    for row in rows:
        flags = agent.check(
            row["source"], row["target"], source_lang="el", target_lang="en"
        )
        flagged = any(f.severity in ("error", "warning") for f in flags)
        expected = row["label"] == "POOR"
        if flagged and expected:
            tp += 1
        elif flagged and not expected:
            fp += 1
        elif not flagged and not expected:
            tn += 1
        else:
            fn += 1
    return {
        "true_positive": tp,
        "false_positive": fp,
        "true_negative": tn,
        "false_negative": fn,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--judge-models", nargs="+", required=True)
    args = parser.parse_args()

    hallucination = _load("ar_el_hallucination")
    fluency = _load("el_en_fluency")
    client = OpenRouterClient()

    print(
        f"hallucination set: {len(hallucination)} cases "
        f"({sum(r['label'] == 'YES' for r in hallucination)} YES)"
    )
    print(
        f"fluency set: {len(fluency)} cases "
        f"({sum(r['label'] == 'POOR' for r in fluency)} POOR)"
    )
    print()

    for model in args.judge_models:
        hall = _run_hallucination(hallucination, client, model)
        flu = _run_fluency(fluency, client, model)
        print(f"judge: {model}")
        print(
            f"  hallucination TP={hall['true_positive']} FP={hall['false_positive']} "
            f"TN={hall['true_negative']} FN={hall['false_negative']}"
        )
        print(
            f"  fluency       TP={flu['true_positive']} FP={flu['false_positive']} "
            f"TN={flu['true_negative']} FN={flu['false_negative']}"
        )


if __name__ == "__main__":
    main()
