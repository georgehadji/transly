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

ro_el is 50 segments from Gheorghe Andreica, "Marturii" - Romanian prison
memoir testimony, run through the project's own PdfParser and Segmenter and
sampled with a fixed seed. It replaced an earlier set of ten composed
sentences, which could not separate the candidates: four models tied at
exactly 5.00/5.00 on it. Real testimony prose is long, subordinate-clause
heavy and full of proper nouns, which is what makes it discriminating.

The source PDF uses the legacy cedilla letters (ş U+015F, ţ U+0163) rather
than Romanian's correct comma-below ș/ț. The dataset stores the normalised
form, matching what parse_document now writes to the database.

el_ko reuses the same Greek sources as el_zh and el_en. No Korean source text
is committed: the Korean New Testament used to validate Hangul parsing and
script detection is a copyrighted translation, so it stays out of the repo and
the models generate the Korean instead.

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
