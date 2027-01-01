"""Schema checks for the committed eval datasets.

The scored eval runners (services/worker/evals/run_quality.py, run_qa.py) are
deliberately kept out of CI - they pay for tokens and depend on third parties -
but their input must stay machine-readable, so CI validates the dataset schema.
"""

import json
from pathlib import Path

import pytest

DATASETS = Path(__file__).resolve().parents[1] / "evals" / "datasets"

# filename suffix -> (keys per row, allowed labels)
SCHEMAS = {
    "quality": ({"source", "reference"}, None),
    "hallucination": ({"source", "target", "label"}, {"YES", "NO"}),
    "fluency": ({"source", "target", "label"}, {"GOOD", "OKAY", "POOR"}),
}

FILENAMES = sorted(path.name for path in DATASETS.glob("*.jsonl"))


def test_datasets_are_found():
    assert FILENAMES


@pytest.mark.parametrize("filename", FILENAMES)
def test_dataset_schema(filename):
    path = DATASETS / filename
    expected_keys, allowed_labels = SCHEMAS[path.stem.rsplit("_", 1)[1]]
    seen = 0
    with path.open(encoding="utf-8") as fh:
        for lineno, line in enumerate(fh, 1):
            line = line.strip()
            if not line:
                continue
            row = json.loads(line)
            assert (
                set(row) == expected_keys
            ), f"{filename}:{lineno} keys {set(row)} != {expected_keys}"
            if allowed_labels is not None:
                assert (
                    row["label"] in allowed_labels
                ), f"{filename}:{lineno} bad label {row['label']!r}"
            seen += 1

    assert seen > 0, f"{filename} is empty"
    # The plan's stated sizes: 12 faithful + 6 fabricated for hallucination,
    # 6 fluency cases, 12 quality pairs. Guard the floor so a truncation is
    # noticed rather than silently shrinking the corpus.
    assert seen >= 6, f"{filename} has only {seen} rows"


def test_hallucination_dataset_has_both_labels():
    path = DATASETS / "ar_el_hallucination.jsonl"
    labels = set()
    with path.open(encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if line:
                labels.add(json.loads(line)["label"])
    assert labels == {"YES", "NO"}
