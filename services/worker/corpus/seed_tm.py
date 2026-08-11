"""Bulk-seed translation memory from aligned corpus pairs.

Deliberately does not use TranslationMemory.add(): that embeds one text per
HTTP call and commits per row, which for a 31k-verse Bible is 31k round trips
against both OpenRouter and Postgres. This batches the embeddings and inserts
per chunk instead.

Resumable. Rows already present for the project are skipped, so an
interrupted run restarts without duplicating rows or re-paying for embeddings
- which matters, because a transient connection reset killed one run at
22292/31071.

Usage:
  python -m services.worker.corpus.seed_tm pairs.jsonl --project-id UUID
"""

import argparse
import json
import sys
import time

from sqlalchemy import select

from services.shared.db import SyncSessionLocal
from services.shared.models_db import TranslationMemoryEntry
from services.worker.embeddings import EmbeddingClient


def load_pairs(path: str) -> list[dict]:
    with open(path, encoding="utf-8") as handle:
        return [json.loads(line) for line in handle if line.strip()]


def embed_with_retry(client, texts: list[str], attempts: int = 5) -> list[list[float]]:
    """Embed with exponential backoff.

    Across a hundred-plus calls a transient reset is normal rather than
    exceptional, and retrying costs nothing on the happy path.
    """
    for attempt in range(attempts):
        try:
            return client.embed(texts)
        except Exception as exc:
            if attempt == attempts - 1:
                raise
            delay = 2**attempt
            print(f"  embed failed ({exc}); retry in {delay}s", file=sys.stderr)
            time.sleep(delay)
    raise RuntimeError("unreachable")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("pairs")
    ap.add_argument("--project-id", required=True)
    ap.add_argument("--provenance", default="corpus", help="stored as model_used")
    ap.add_argument("--batch", type=int, default=256)
    ap.add_argument("--limit", type=int)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    pairs = load_pairs(args.pairs)
    if args.limit:
        pairs = pairs[: args.limit]

    # Dedupe within the file as well as against the database. Parallel
    # passages (1 Chr 10:1 and 1 Sam 31:1, say) are byte-identical in some
    # translations, and two rows with the same source text just crowd each
    # other out of the top-k. A differing target is kept: those are genuine
    # variant renderings and worth having.
    with SyncSessionLocal() as session:
        existing = {
            (row[0], row[1])
            for row in session.execute(
                select(
                    TranslationMemoryEntry.source_text,
                    TranslationMemoryEntry.target_text,
                ).where(TranslationMemoryEntry.project_id == args.project_id)
            )
        }

    todo, seen = [], set(existing)
    for pair in pairs:
        key = (pair["source_text"], pair["target_text"])
        if key in seen:
            continue
        seen.add(key)
        todo.append(pair)

    print(f"pairs in file : {len(pairs)}", file=sys.stderr)
    print(f"already seeded: {len(pairs) - len(todo)}", file=sys.stderr)
    print(f"to insert     : {len(todo)}", file=sys.stderr)
    if args.dry_run or not todo:
        return

    client = EmbeddingClient()
    started = time.perf_counter()
    inserted = 0

    for offset in range(0, len(todo), args.batch):
        chunk = todo[offset : offset + args.batch]
        # The source side is embedded, because search() matches an incoming
        # segment against source_text.
        vectors = embed_with_retry(client, [p["source_text"] for p in chunk])

        with SyncSessionLocal() as session:
            session.add_all(
                [
                    TranslationMemoryEntry(
                        project_id=args.project_id,
                        source_text=pair["source_text"],
                        target_text=pair["target_text"],
                        embedding=vector,
                        model_used=args.provenance,
                        # search() filters approved_only=True by default, so an
                        # unapproved row would never be retrieved. Corpus text
                        # is human translation, so it qualifies.
                        approved=1,
                    )
                    for pair, vector in zip(chunk, vectors)
                ]
            )
            session.commit()

        inserted += len(chunk)
        elapsed = time.perf_counter() - started
        rate = inserted / elapsed if elapsed else 0
        eta = (len(todo) - inserted) / rate if rate else 0
        print(
            f"{inserted}/{len(todo)}  {rate:.0f}/s  eta {eta/60:.1f}m",
            file=sys.stderr,
        )

    print(f"done: inserted {inserted}", file=sys.stderr)


if __name__ == "__main__":
    main()
