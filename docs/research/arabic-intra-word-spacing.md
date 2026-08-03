# B4 — Arabic intra-word spacing: research note

Status: **research only, no shipped heuristic.** This is the item most likely
to silently corrupt text, and a first attempt already damaged correct output
(see below). Read this before anyone tries to "just collapse spaces after
diacritics".

## 1. The defect

The Arabic book's text layer splits some words at the diacritic that justifies
them. Observed in the real extraction:

| Extracted | Correct | Consequence |
|---|---|---|
| `الرّ وم` | `الروم` | translated as *Ρομ* (the Roma people) instead of *Ρωμιοί* |
| `المتوسّ ط` | `المتوسط` | same word split mid-way |
| `األبيض` (lam-alef) | `الأبيض` | already handled by `repair_arabic_text` |

## 2. Why the naive fix corrupts text

A first attempt collapsed spaces after case-ending diacritics (`ّ`, `ُ`, `ِ`,
`َ` ...). It damaged correct text:

```
شعوبُ البحر   →   شعوبُالبحر   (WRONG: "peoples of the sea" welded together)
```

Vocalised Arabic **ends words on case-ending diacritics routinely**
(`شعوبُ` is a complete word ending in `ُ`), so "space after a harakat" cannot
distinguish a spurious split from a real word boundary. The existing
`repair_arabic_text` docstring already warns about exactly this and does not
repair it.

## 3. Options, in order of preference

### Option 1 — validate candidate joins against an Arabic wordlist

Join only when **the merged form is a word and the split forms are not both
words**:

- `الرّ وم` → `الروم` — a word; split halves `الرّ` / `وم` are not both words → join.
- `شعوبُ البحر` → `شعوبُالبحر` — split halves **are both words** → never join.

Costs:
- Needs a good Arabic morphological dictionary (e.g. Hunspell `ar` data, or a
  frequency list) that covers vocalised forms. Vocalisation variants make
  lookups unreliable: `شعوبُ` with a case ending won't be in a lemmatised
  dictionary.
- Wordlist gaps silently under-join (safe) or, worse, a rare-but-real word
  gets welded (unsafe).

### Option 2 — reconstruct from glyph positions (preferred)

The cause, not the symptom: a real inter-word gap is **wider** than the
letter-spacing gap inside a word. PyMuPDF exposes per-character bounding
boxes (`page.get_text("rawdict")` / `"dict"` spans with `chars`), so:

1. For each candidate split (space after diacritic), compare the horizontal
   advance between the glyphs on either side against the within-word median
   advance of the same line.
2. Join only when the gap is a multiple of the letter-spacing gap, i.e. it is
   a real inter-word space that the extractor inserted *inside* the word.

This uses geometry the extraction already produced and needs no dictionary.

Costs:
- Per-character bbox plumbing in `PdfParser` (the current pipeline reads
  `get_text("blocks")`, which has no char geometry).
- Justified Arabic stretches inter-word gaps with kashida; the gap ratio
  heuristic must be measured, not assumed.

## 4. Verification (do this before shipping any join)

A labelled set drawn from the actual book. Minimum required cases, with
`شعوبُ البحر` as the must-not-join:

| Case | Verdict |
|---|---|
| `الرّ وم` → `الروم` | must join |
| `المتوسّ ط` → `المتوسط` | must join |
| `شعوبُ البحر` → stays split | must NOT join |
| `األبيض` (lam-alef, already repaired) | untouched |
| `بكلِّ وداعةٍ، إلى أنْ تبلغَ بشارة` | untouched (real boundaries) |

Validate against the whole book: any join that changes the word count of a
line by more than the number of spurious splits is suspect.

## 5. Recommendation

Do **not** implement Option 1 as a first pass — the wordlist approach is the
safe-looking trap; its failure mode (welding two real words) is exactly the
corruption B4 exists to prevent. Implement Option 2 against per-character
bboxes, gated behind the labelled set above, and keep `repair_arabic_text`
unchanged in the meantime: the `الرّ وم` → *Ρομ* failure is a handful of
segments, while a bad join heuristic would corrupt thousands.
