"""Align two ebible.org verse-per-line texts into translation-memory pairs.

ebible.org publishes Bibles as "<USFM> <chapter>:<verse> <text>" lines using
the same book codes across languages, so aligning two of them is an inner join
on the reference. No fuzzy matching and no layout heuristics, which is the
whole reason this exists rather than a PDF parser: reconstructing verse
boundaries from a typeset PDF means fighting hyphenation, footnote apparatus
and running heads for a result that is strictly worse.

Fetch sources from https://ebible.org/Scriptures/<id>_vpl.zip, e.g.
eng-web (World English Bible) and spaRV1909 (Reina-Valera 1909); both are
public domain. Verify the licence of anything else before seeding it.

Usage:
  python -m services.worker.corpus.align_vpl SOURCE.txt TARGET.txt --out pairs.jsonl
"""

import argparse
import json
import re
import sys

LINE = re.compile(r"^([A-Z0-9]{3}) (\d+):(\d+) (.+)$")

# ebible emits a placeholder rather than omitting a verse the edition lacks.
EMPTY = {"", "-", "--"}


def load(path: str) -> dict[str, str]:
    """Map "BOOK chapter:verse" -> verse text."""
    verses: dict[str, str] = {}
    with open(path, encoding="utf-8") as handle:
        for line in handle:
            match = LINE.match(line.rstrip("\n"))
            if not match:
                continue
            book, chapter, verse, text = match.groups()
            text = text.strip()
            if text in EMPTY:
                continue
            verses[f"{book} {chapter}:{verse}"] = text
    return verses


def align(
    source: dict[str, str], target: dict[str, str], min_chars: int = 15
) -> list[dict]:
    """Inner-join two verse maps on the reference.

    Very short verses are dropped: a two-word verse retrieved as a few-shot
    example teaches register but not much else, and it crowds out a longer
    neighbour that would.
    """
    pairs = []
    for ref in sorted(source.keys() & target.keys()):
        src, tgt = source[ref], target[ref]
        if len(src) < min_chars or len(tgt) < min_chars:
            continue
        pairs.append({"ref": ref, "source_text": src, "target_text": tgt})
    return pairs


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("source", help="verse-per-line file for the SOURCE language")
    ap.add_argument("target", help="verse-per-line file for the TARGET language")
    ap.add_argument("--out", required=True)
    ap.add_argument("--min-chars", type=int, default=15)
    args = ap.parse_args()

    source, target = load(args.source), load(args.target)
    pairs = align(source, target, args.min_chars)

    with open(args.out, "w", encoding="utf-8") as out:
        for pair in pairs:
            out.write(json.dumps(pair, ensure_ascii=False) + "\n")

    shared = source.keys() & target.keys()
    print(f"source verses : {len(source)}", file=sys.stderr)
    print(f"target verses : {len(target)}", file=sys.stderr)
    print(f"shared refs   : {len(shared)}", file=sys.stderr)
    print(f"source only   : {len(source.keys() - target.keys())}", file=sys.stderr)
    print(f"target only   : {len(target.keys() - source.keys())}", file=sys.stderr)
    print(f"pairs written : {len(pairs)}", file=sys.stderr)


if __name__ == "__main__":
    main()
