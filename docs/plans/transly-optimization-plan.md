# Transly Optimization Plan

Follow-up to [transly-implementation-plan.md](transly-implementation-plan.md). That
document describes the system as designed. This one describes what running two real
books through it revealed, and how to close the gap.

Every item below is traceable to an observation, not a hunch. Where a number appears,
it was measured; where something is unproven, it says so.

---

## 1. Where this comes from

Two books were pushed end to end:

- **Άγιος Παΐσιος, Λόγοι Α´–Ε´** — polytonic Greek, 962 pages, 10,581 segments.
- **شمسي لن تغيب** — Arabic PDF, 496 pages, 5,775 segments.

The pipeline completed both. The defects below are what completion exposed: things
that do not throw, do not fail a test, and quietly degrade the product.

### Already landed (branch `fix/e2e-pipeline`)

Listed so the plan starts from the truth rather than repeating finished work.

| Area | Change |
|---|---|
| Build/startup | Turbo 2 `tasks` key; `Settings` accepts all `.env` keys; alembic `sys.path`; `.env` resolved absolutely |
| Worker | Celery task modules registered individually; worker loads `.env`; worker deps complete |
| Correctness | Headings segmented so they get translated; `metadata_` actually persists; rate-limit window no longer locks out pollers |
| Arabic | Reversed lam-alef repaired (7,455 occurrences, word-initial only) |
| QA | Verdicts parsed as whole words; hallucination prompt rewritten; judge model changed (8/12 → 0/12 false positives) |
| Models | `gpt-5.6-terra` strong, `qwen3.7-plus` cheap, vendor-diverse fallback chain |
| Architecture | `services/shared/models.py` as single source of truth, enforced by tests |
| Performance | `MAX_TRANSLATION_WORKERS` 3 → 12 (3 → 11.5 segments/min) |

---

## 2. Architectural constraints

The plan respects the existing shape. Nothing here proposes restructuring.

```
services/shared     constants, schemas, model registry   (no deps on api/worker)
services/api        FastAPI: routers, crud, auth, models (owns the ORM)
services/worker     Celery: parsers, router, agents, exporters
apps/web            Next.js reviewer UI
```

Three rules already hold and must continue to:

1. **`services/shared` depends on nothing else.** It is the only module both API and
   worker may import freely.
2. **Model ids, endpoints, pricing and tunables live in `services/shared`.** Enforced
   by `services/worker/tests/test_single_source_of_truth.py`, which fails the build on
   a stray vendor-prefixed literal, provider URL, or `os.getenv("...KEY")`.
3. **Secrets come from `services.api.config.Settings`**, never the environment directly.

### Patterns worth adopting

Chosen because the code already leans this way, not to add vocabulary.

| Pattern | Where | Why it earns its place |
|---|---|---|
| **Table-driven dispatch** | model selection per language pair | Replaces branching that would otherwise grow one arm per pair |
| **Strategy** | `RoutingPolicy` | Escalation and first-pick are separate decisions; today both are baked into `SegmentClassifier` |
| **Chain of Responsibility** | provider fallback | Already the shape of `TranslationGateway`; needs ordering to become dynamic |
| **Ports and adapters** | `DocumentParser` ABC | Already correct. `.doc` support slots in as another adapter |
| **Pipeline** | `QAPipeline` | Already correct. Escalation hangs off its output |
| **Circuit breaker** | `CircuitBreaker` | Exists; extend from binary open/closed to a health score |

### Patterns to refuse

State plainly so nobody adds them later "for consistency":

- **No DI container.** Constructor defaults (`client: X | None = None`) already make
  every agent and client testable. `test_qa_agents.py` proves it with a 10-line stub.
- **No CQRS or event sourcing.** One writer, one reader, no audit requirement.
- **No microservice split.** API and worker share `services.api.models` deliberately.
- **No abstract factory** over a single parser family. `ParserFactory` is a dict lookup
  and should stay one.
- **No plugin/entrypoint system for models.** A dict in `services/shared/models.py` is
  the correct amount of indirection.

---

## 3. Workstreams

Ordered by value per unit of risk. Each item: evidence → change → verification.

---

### A. Routing and model selection

#### A1. Per-language-pair model table

**Evidence.** Model ranking is not stable across pairs. Blind scoring (a strong judge,
never shown which model produced which text; 1–5, mean of adequacy and fluency):

| model | el/ar books | Korean |
|---|---|---|
| `anthropic/claude-sonnet-5` | 4.00 | **4.90** |
| `openai/gpt-5.6-terra` | **4.86** | 4.80 |
| `qwen/qwen3.7-plus` | 4.43 | 4.30 |
| `google/gemini-3.6-flash` | 1.57 | — |

`claude-sonnet-5` is fifth on one set and first on the other. Two global constants
cannot express that.

**Change.** In `services/shared/models.py`:

```python
@dataclass(frozen=True)
class ModelTier:
    cheap: str
    strong: str

DEFAULT_TIER = ModelTier(cheap=TRANSLATION_MODEL_CHEAP, strong=TRANSLATION_MODEL_STRONG)

MODEL_ROUTES: dict[tuple[str, str], ModelTier] = {
    ("ko", "en"): ModelTier(cheap="deepseek/deepseek-v4-flash-0731",
                            strong="anthropic/claude-sonnet-5"),
}

def tier_for(source: str, target: str) -> ModelTier:
    return MODEL_ROUTES.get((source, target), DEFAULT_TIER)
```

`SegmentClassifier.classify` calls `tier_for(source_lang, target_lang)` instead of
reading module constants. Frozen dataclass because a tier is a value, and immutability
is the house style (`TranslationStrategy` is already `frozen=True`).

**Verification.** Extend `test_single_source_of_truth.py` so every model named in
`MODEL_ROUTES` must appear in `MODEL_PRICING` — the check that already exists for the
fallback chain. Add a classifier test asserting a routed pair differs from the default.

**Risk.** Low. Additive; unrouted pairs keep current behaviour.

---

#### A2. Tier cascading driven by QA, not by guesswork

**Evidence.** `SegmentClassifier._is_complex` decides the tier *before* translating,
from length, newline count and tab count. Those are proxies for difficulty, not
measures of it. Meanwhile `QAPipeline` produces a real quality signal and nothing
consumes it — a `qa_flagged` segment is handed to a human, never retried.

**Change.** Introduce an escalation policy invoked by `_translate_segment` in
`services/worker/tasks/translate_document.py`:

```python
class EscalationPolicy(Protocol):
    def should_escalate(self, flags: list[QAFlag], attempt: int) -> bool: ...

class EscalateOnQaError:
    """Retry once on the strong tier when QA reports a real defect."""
    def should_escalate(self, flags, attempt):
        return attempt == 0 and any(f.severity == "error" for f in flags)
```

Flow becomes: translate on cheap tier → QA → if policy says escalate, retranslate on
strong tier → QA again → keep the better result. Record `escalated: true` and both
model ids in `Segment.metadata_` so the dashboard can show what escalation bought.

**Why `Protocol` and not an ABC.** Structural typing keeps the policy a plain object
with no import coupling, matching how `QAAgent` implementations are already swapped in
tests.

**Ordering constraint.** This depends on the hallucination-agent fix already landed.
Against the old agent, 71% of Arabic segments carried a spurious `error` flag, so
escalation would have fired on nearly everything and cost more than routing everything
strong. **Do not implement A2 without first confirming the false-positive rate on the
target language pair.**

**Verification.** Unit-test the policy in isolation. Integration-test with a stub
gateway asserting exactly two provider calls on an error flag and one otherwise.

**Risk.** Medium — directly multiplies cost if the QA signal is noisy. Gate behind a
setting (`escalation_enabled`, default off) until measured per pair.

---

#### A3. Use translation-memory distance as a routing input

**Evidence.** `TranslationMemory.search` already computes pgvector cosine distance and
`get_examples` already reranks. A segment with a close approved match is nearly solved,
yet routing ignores this entirely.

**Change.** Pass the best TM distance into `classify`. Below a threshold (start at 0.10,
tune), force the cheap tier regardless of the complexity heuristic — the few-shot
example carries the difficulty.

**Verification.** Classifier tests at distances either side of the threshold. Measure
the cheap/strong split before and after on a fixed document.

**Risk.** Low, and it only ever routes *down*, so the blast radius is cost, not quality
— bounded further by A2 escalating anything QA dislikes.

---

#### A4. Health-aware fallback ordering

**Evidence.** `FALLBACK_OPENROUTER_MODELS` is static. `google/gemini-1.5-flash-latest`
sat in it returning HTTP 400 `"not a valid model ID"` until probed by hand. Separately,
`deepseek-v4-flash` returned null completions on 3 of 7 calls — a failure mode a static
list cannot react to.

**Change.** `CircuitBreaker` already records success and failure per provider. Add a
rolling success rate and have `TranslationGateway` order candidates by it, preserving
the configured order as the tie-break. A model failing every call sinks to last within
one document instead of being retried first on every segment.

**Verification.** Unit-test the ordering function against synthetic health records. Do
not assert on live providers.

**Risk.** Low. Ordering only; the set of candidates is unchanged.

---

#### A5. Bring the eval harness into the repository

**Evidence.** Every model decision in this plan rests on two throwaway scripts in a
scratchpad directory. They are the most valuable artefacts produced and they are not
version-controlled.

**Change.** `services/worker/evals/` containing:

- `datasets/<pair>.jsonl` — labelled cases. Two exist and should be committed:
  12 faithful pairs plus 6 with injected fabrication (hallucination), and 6 labelled
  fluency cases.
- `run_quality.py` — blind translation scoring, judge never sees model identity.
- `run_qa.py` — false-positive and true-positive counts per judge model.
- A pytest marker so evals never run in normal CI (they cost money and hit the network).

**Why this matters more than it looks.** Automating model choice from a public
leaderboard would have selected `gemini-3.6-flash`, which scores 1.57/5 on this actual
text. Autonomy has to be grounded in the project's own corpus.

**Verification.** The harness is the verification. CI runs only the dataset schema
check; a maintainer runs the scored evals deliberately.

---

### B. Extraction quality

The Arabic PDF showed the pipeline is only as good as its text layer.

#### B1. Strip running headers and footers

**Evidence.** Output contained `9—Μαδκμάλα` (the running header `المقدمة`, mangled by
kashida stretching) and `12 Ο ήλιος δεν θα δύσει` (the book's own title). 22 segments
were header or page-number debris. These are translated, QA'd, and billed.

**Change.** A pre-segmentation filter in `PdfParser`: collect first and last text blocks
per page, and drop any whose normalised text repeats across a threshold share of pages
(start at 40%). Page numbers vary, so normalise digits out before comparing. This is a
document-level pass, so it belongs in `parse`, after block collection.

**Verification.** Unit-test the repetition detector on synthetic pages. Assert the
Arabic book yields zero segments matching the known header strings.

**Risk.** Medium — a short repeated *heading* could be misread as a header. Mitigate by
requiring the block to sit in the top or bottom margin band, not merely repeat.

#### B2. Repair bidi punctuation displacement

**Evidence.** 65 of 194 output paragraphs (34%) begin with stray punctuation:
`.Ο Γερμανός που θέλησε...`. Extraction places the RTL sentence-final stop at the
visual start.

**Change.** Extend `repair_arabic_text`: a line beginning with `.`، `؟`، `!` or `،`
followed by a letter, where the line does not otherwise end in terminal punctuation,
moves that mark to the end. Narrow, same spirit as the lam-alef rule.

**Verification.** Table-driven tests including a line that legitimately starts with an
ellipsis, which must be left alone.

#### B3. Script-aware heading detection

**Evidence.** `PdfParser._is_likely_heading` tests `text.isupper()`. Arabic has no case,
so it never fires; a 496-page book yielded 21 "chapters", most of them Latin
bibliography lines. The same hole applies to Korean, Chinese and Japanese.

**Change.** Replace the case test with signals that survive scriptlessness: font size
relative to the page median (PyMuPDF exposes this via `get_text("dict")` spans), line
length, isolation between blank lines, and position. Keep `isupper()` as one signal for
cased scripts rather than the only one.

**Verification.** Assert chapter counts within a sane band for both books. Guard against
the current failure with a test that Arabic headings are detected at all.

#### B4. Intra-word spacing — research, do not guess

**Evidence.** `الرّ وم` extracts with a space inside the word and was translated as
*Ρομ* (the Roma people) instead of *Ρωμιοί*. A first attempt to collapse spaces after
diacritics **damaged correct text**: `شعوبُ البحر` ("peoples of the Mediterranean")
became `شعوبُالبحر`, because vocalised Arabic ends words on case-ending diacritics
routinely.

**Change.** Do not ship a heuristic. Options, in order of preference:

1. Validate candidate joins against an Arabic wordlist; join only when the merged form
   is a word and the split forms are not both words.
2. Reconstruct from glyph positions — a real inter-word gap is wider than a
   letter-spacing gap, and PyMuPDF exposes per-character bounding boxes.

Option 2 is the more correct fix because it uses the cause rather than the symptom.

**Verification.** A labelled set of joins and non-joins drawn from the actual book,
including `شعوبُ البحر` as a must-not-join.

**Risk.** High if rushed. This is the item most likely to silently corrupt text, which
is why it is specified as research rather than an implementation.

#### B5. Native `.doc` ingestion

**Evidence.** A 7.4 MB Word 97 file was rejected; it had to be converted by hand
through Word COM. The error now names the conversion, which is a stopgap.

**Change.** A `DocParser` adapter behind the existing `DocumentParser` port that shells
out to LibreOffice (`soffice --headless --convert-to docx`) and delegates to
`DocxParser`. Register in `ParserFactory`; add `.doc` to `ALLOWED_EXTENSIONS` **only
when the binary is present**, so the actionable error survives where it is not.

**Risk.** Adds ~400 MB to the worker image. Weigh against how often `.doc` arrives; if
rare, keep the current clear error instead. **Decision required before building.**

---

### C. Output correctness

#### C1. Detect untranslated output

**Evidence.** Three paragraphs of the Arabic run were marked `translated` while their
target text was still Arabic. The provider returned the source unchanged and nothing
noticed.

**Change.** A cheap deterministic check in `ConsistencyAgent` — no LLM call. If target
equals source, or the target's dominant Unicode script matches the *source* language
rather than the target, flag `error`. `SegmentClassifier._script_matches_language`
already contains the script logic; extract it into `services/shared` so both use one
implementation.

**Verification.** Direct unit tests. This is the highest value-per-line item in the plan.

#### C2. Stop the placeholder chapter title leaking

**Evidence.** `Document` appears as a heading in exported files. Both parsers seed
`current_chapter = Chapter(title="Document")` for pre-heading front matter.

**Change.** Seed with `title=None`. The exporter already handles untitled chapters, and
heading segments now carry the real headings anyway.

#### C3. Terminology consistency through the glossary

**Evidence.** The Arabic book's central term `الروم` came out as `Ρωμαίοι` ×15,
`Ρώμη` ×13, `Ρωμαίων` ×8, plus `Ρομ` and `Ρόμ`. `Ρώμη` is the *city*; `Ρομ` is the
*Roma people*. The book's thesis is precisely that Rūm ≠ Romans, and the translation
erases the distinction.

**Change.** No new mechanism — `GlossaryEntry`, `TerminologyAgent` and glossary-aware
prompting already exist end to end. What is missing is (a) glossary terms are not
injected for DeepL-routed segments, only for OpenRouter ones, and (b) nothing surfaces
"this term rendered N different ways" to the reviewer.

Add a **terminology variance report** to the dashboard: for each glossary term, the
distinct target renderings and their counts. That turns an invisible problem into a
reviewable list.

**Verification.** Dashboard test over a fixture with known inconsistent renderings.

---

### D. Observability and cost

#### D1. Attribute QA spend

**Evidence.** `Segment.cost` records only the translation call. QA runs two LLM judges
per segment — on a 10,581-segment book that is ~21,000 uncounted calls. Reported cost is
therefore systematically understated.

**Change.** Have `QAPipeline.run` return cost alongside flags and accumulate it into
`Segment.cost`, or add `Segment.qa_cost` if the split matters for reporting. The latter
is preferable: it keeps "what did translation cost" answerable.

#### D2. Per-stage timing

**Evidence.** Diagnosing the 56-hour projection required reading worker logs and
counting HTTP lines by hand. Each segment makes ~5 round trips; which one dominates is
currently unknowable.

**Change.** Record elapsed milliseconds per stage (embed, rerank, translate, QA) in
`Segment.metadata_`. No new infrastructure; the column exists.

---

### E. Security

#### E1. `SECRET_KEY` is still the shipped placeholder

**Evidence.** `.env` contains `generate-a-strong-random-secret-key-here`. Project API
keys are `HMAC-SHA256(project_id, SECRET_KEY)` (`services/api/auth.py::derive_project_key`),
so anyone knowing the default can derive a valid key for **any** project id.

**Change.** Two parts:

1. Validate at startup — refuse to boot when `secret_key` is the placeholder or under
   32 bytes. `Settings` is the right place; a `field_validator` fails fast and loudly.
2. Rotate. This invalidates every existing project key, so it is an operator decision,
   not a code change. Document the consequence.

**Verification.** Test that `Settings` rejects the placeholder.

**This is the highest-severity item in the document.** It is listed under E only because
the ordering is by workstream, not by urgency.

#### E2. Known gap, deliberately unchanged

`GET /projects/{id}` is public so a lost key can be recovered. CLAUDE.md marks this as
known and intentional. Recorded here so it is not "fixed" by accident during E1.

---

### F. Languages

#### F1. Korean, and hardening the script rule

**Evidence.** `SUPPORTED_LANGUAGES` is `{ar, el, en, sv}`. Separately,
`_script_matches_language` falls through to a Latin-letter check for unknown codes, so
it returns `True` for `"hello"` tagged `ko` — Latin text would route to DeepL as Korean.

**Change.** Follow the five-step lockstep in CLAUDE.md (`constants.py`,
`packages/shared/src/types/project.ts`, `DEEPL_SUPPORTED` plus the DeepL code maps,
`RTL_LANGUAGES` if applicable, and a script rule). Then harden the fallback: an
unrecognised language code should raise rather than silently accept Latin text.

**Verification.** The existing `test_classifier.py` pattern covers this well; add
Hangul positive cases and a Latin-tagged-as-Korean negative.

---

## 4. Sequencing

Dependencies are real; the order matters.

**Phase 1 — correctness and safety.** No dependencies, highest value.
`E1` (secret validation) · `C1` (untranslated detection) · `C2` (placeholder title) ·
`B2` (bidi punctuation).

**Phase 2 — make decisions measurable.** Everything after this leans on it.
`A5` (eval harness in repo) · `D1`, `D2` (cost and timing attribution).

**Phase 3 — routing.** Requires Phase 2 to prove it helped.
`A1` (per-pair table) → `A3` (TM distance) → `A4` (health ordering) → `A2` (cascading,
last because it is the riskiest and needs per-pair false-positive rates from A5).

**Phase 4 — extraction.** Independent of routing; can run in parallel with Phase 3.
`B1` (headers) · `B3` (script-aware headings) · `C3` (terminology report).

**Phase 5 — decisions required before work starts.**
`B4` (intra-word spacing — research first) · `B5` (`.doc` support — image size
trade-off) · `F1` (Korean — only if actually needed).

---

## 5. Verification strategy

The existing suite is the model: 80 tests, no network, sub-minute.

- **Keep evals out of CI.** They cost money and depend on third parties. Mark them and
  run deliberately.
- **Test decisions, not literals.** `test_classifier.py` asserted `"gpt-4o" in model`
  and broke on a model swap; it now asserts against the tier constant. Apply that rule
  to every new routing test.
- **Every fix here gets a test named after the observed failure**, so the regression is
  documented by the test name rather than by a comment.
- **The single-source-of-truth tests are load-bearing.** They are what stops model ids
  scattering again. Extend them as new tables are added; never weaken them to make a
  change pass.

---

## 6. Open questions

Genuine decisions, not rhetorical ones:

1. **Rotate `SECRET_KEY` now or at first deploy?** Rotating invalidates existing project
   API keys. Operator's call.
2. **Is `.doc` common enough** in real intake to justify a LibreOffice layer in the
   worker image?
3. **What is the acceptable escalation rate for A2?** Escalating 10% of segments is
   cheap insurance; 70% costs more than routing everything strong.
4. **Should DeepL-routed segments receive glossary injection?** DeepL supports a
   glossary API; using it would fix C3 at the source rather than reporting on it.
5. **Which language pairs actually matter?** A1 and A5 both scale with the number of
   pairs taken seriously. Three well-tuned pairs beat eight guessed ones.
