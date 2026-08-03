"""Committed eval datasets for grounding model choice in the project's own corpus.

Every model decision in the optimization plan rests on blind scoring of real
segments from the two books run through the pipeline. Those labelled cases
used to live in a scratchpad directory; this is where they live now, so the
next model decision starts from data instead of a public leaderboard.

Provenance: the Arabic sources are real sentences extracted from the Arabic
book (Texts/My Syn shall not fade (Final).pdf); the Greek/English pairs come
from segments already exercised by the repo's own tests and from the plan's
quotes. Labels are ground truth a maintainer verified; extend the sets as new
pairs are evaluated, and never silently edit a label without re-verifying.

el_zh reuses the same Greek sources as el_en, so a model's Chinese output is
scored on the identical corpus its English output was scored on.

ro_el is the one set NOT drawn from a book: Transly has no Romanian corpus
yet, so those ten sentences were composed to mirror the Greek set clause for
clause (same registers, plus the ș/ț/ă/î diacritics). Treat its numbers as
weaker evidence than the corpus-backed pairs, and replace it with real
segments as soon as a Romanian document goes through the pipeline.

quality sets carry "reference": null where no human translation exists. The
blind judge scores adequacy against the source, so it never reads the
reference field; it is there for future reference-based metrics.

Schema (one JSON object per line):

  quality:      {"source": str, "reference": str | null}
  hallucination: {"source": str, "target": str, "label": "YES" | "NO"}
                YES = the target contains a fabricated fact absent from the
                source; NO = faithful (the hallucination agent must not flag).
  fluency:      {"source": str, "target": str, "label": "GOOD" | "OKAY" | "POOR"}
"""
