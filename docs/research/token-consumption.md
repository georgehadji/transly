# Minimising token consumption

Everything here is measured against this repo's own code and corpora, not
estimated. Reproduce with the commands in each section.

## Status

Implemented: skip segments with no letters, exact-duplicate short-circuit,
one combined judge call instead of two, a cache breakpoint on every system
prompt, real billed cost instead of a local estimate, and a
`REASONING_ENABLED` switch.

Measured effect on the Romanian memoir: **6468 -> 3820 LLM calls, 41% fewer.**

Batching: the JUDGE is batched (section 3b), translation is not. Section 2
explains why translation batching stayed withdrawn even after DeepL died.

Baseline corpus: the Romanian memoir (`Gheorghe Andreica - Marturii.pdf`),
120 pages, parsed and segmented by the project's own `PdfParser` + `Segmenter`.

  segments             2156
  unique segments      2033  (123 duplicate sends, 5%)
  average segment      73 chars = ~18 tokens

## What a single segment actually costs

`QAPipeline` runs four agents. Two are deterministic; two are LLM judges. So a
segment is **three** token-billed calls, not one:

| call | fixed boilerplate | variable |
|---|---|---|
| translation (`build_translation_prompt`) | 79 tok | source + glossary + up to 5 TM examples |
| `FluencyAgent` | 57 tok | source + target |
| `HallucinationAgent` | 265 tok | source + target |

The source text is sent **three times** per segment, the target **twice**.

Fixed boilerplate is 401 tokens against ~18 tokens of actual content:

> **boilerplate/content ratio = 22x**

The hallucination judge alone is 265 tokens of fixed instructions - the
"what is NOT fabrication" list - re-sent for every segment. Over this one
book that is 2156 x 401 = **864,556 tokens of pure boilerplate**.

## 1. Restore DeepL - WITHDRAWN once it stopped being free

**This section's original recommendation was wrong and is kept for the
record.** It priced DeepL at zero, because the Free tier had not yet run out.
It has: `/usage` reports 500,000 of 500,000 characters used, 0 remaining.

Priced against the paid tier the conclusion inverts. Per 1,000,000 source
characters:

    qwen3.7-plus  translate $0.40 + combined judge $0.16 =  $0.56
    qwen3.7-max   translate $1.48 + combined judge $0.74 =  $2.21
    DeepL API Growth  EUR 29.75/month, 1M chars included  = ~$32

**Paid DeepL is roughly 57x the cost of routing the same characters through
qwen3.7-plus, and 14x qwen3.7-max.** Model prices collapsed; a dedicated MT
API priced per character did not follow. Do not buy DeepL API Growth to save
money on translation - it does the opposite.

DeepL may still earn its price on quality or latency for short simple
segments, but that is unmeasured here: every eval in this repo compares LLMs
against each other, never against DeepL. Measuring it needs a working key.

Nothing is broken meanwhile. `TranslationGateway` already falls through to the
OpenRouter chain, which is why translation kept working after the quota ran
out.

Two product traps, both of which cost time:

- **DeepL Pro and the DeepL API are separate products.** A DeepL Pro
  subscription - the web translator, sold per user with a file-translation
  count - grants no API access at all. DeepL's own pricing page says
  "Developer does not include access to the web translator" from the other
  direction. Only an API plan changes what `DEEPL_API_KEY` can do.
- **The free allowance is not obviously renewable.** This key reports the
  legacy 500k limit; the current signup page instead advertises a *one-time*
  credit of 1 million characters on the Developer plan. Do not assume waiting
  restores service - check the account's usage page for a reset date.

### Original section, kept for the record

    SegmentClassifier over the real book, ro->el:
    segments  2156   deepl-routable 1897 (87%)
    chars   156,364  via deepl   153,471 (98%)

**98% of characters in a real book never need an LLM at all.** They route to
DeepL by design. The account is currently over quota (HTTP 456 on every call)
and `TranslationGateway` falls through to OpenRouter, so right now the whole
book is being paid for at LLM rates.

Nothing below comes close to this. It is also not a code change - the Free
tier is a hard 500k char/month quota that resets monthly; DeepL API Pro is
metered. `DeepLClient` already auto-detects Pro vs Free from the key format,
so only `.env` changes.

## 2. Batching - recommended, then withdrawn on measurement

The arithmetic looked compelling: 401 tokens of boilerplate against 18 tokens
of content, so batching 20 segments per call would cut 864,556 boilerplate
tokens to 43,227.

Then the LLM-routed cohort was actually examined:

    total 2156   llm-routed 259   average llm-routed segment: 11 characters
    llm-routed samples: '.'  '.'  '2'  '3'  'GHEORGHE  ANDREICA'

87% of segments go to DeepL by count but **98% by character**, so what reaches
a model is not the long complex prose the batching case assumed - it is the
short fragments that fail the script check. Batching them would amortise
boilerplate across page numbers.

The fragments should not be translated at all, which is section 2b. Once they
are gone, what remains going to a model is genuinely long text, where a
401-token overhead is a modest percentage rather than 22x. Batching was not
implemented: it buys little here and costs real error isolation (a malformed
batch response damages 20 segments instead of 1) and honest per-segment cost
attribution.

Revisit if DeepL stays unavailable, since then every segment reaches a model
and the arithmetic changes back.

## 2b. Skip segments with no letters (implemented)

241 of 2156 segments (11%) contain no letter in any script: page numbers, rule
lines, a lone full stop. Each was costing an embedding, a rerank, a
translation and two judge calls to hand back the digits it was given - and the
QA agents then flagged the result, because a bare "2" has no counterpart to
check against.

`has_letters` in `services/shared/scripts.py`; the early return is in
`_translate_segment`, before the embedding call.

## 2c. Exact-duplicate short-circuit (implemented)

`TranslationMemo` memoises by exact source string for the duration of one
document run.

Worth recording that the first estimate here was wrong. Counting duplicates
over all segments gave 123 (5%); counting them over segments that survive the
no-letters skip gives **5**. Nearly every duplicate was itself a page number,
so section 2b had already removed it. The memo stays because it is a
dictionary and costs nothing, but it is not the 5% win it first appeared.

## 3b. Batch the judge (implemented)

Once DeepL was gone for good, every segment reached a model and the numbers
were re-taken on the same book, counting only segments that survive the
no-letters skip:

    segments reaching an LLM        1915
    boilerplate  687,485 tokens  vs  content ~117,000     ~6:1
    median segment                  68 chars

Of the 359 boilerplate tokens a segment costs, 280 are the judge's fixed
rules. Emitting them once per JUDGE_BATCH_SIZE (20) segments instead of once
each takes that from 536k tokens to 27k on this book.

`CombinedJudgeAgent.check_batch` numbers each pair and matches verdicts back
by their `[n]` marker rather than by line position, so a reordered or short
reply cannot attach one segment's verdict to another. Any item the model does
not answer is re-judged individually - a partial batch costs one extra call
per missing item instead of silently passing segments nothing checked.

Live check on el->zh, four pairs with one deliberate fabrication: correct
verdicts, and 20 milli-cents against 40 for the same four judged singly.

Two consequences worth knowing:

- QA moved to a second phase, so `_translate_segment` leaves a segment
  `pending` until it is judged. A crash between the phases re-translates
  rather than shipping something unjudged.
- Batching is skipped entirely when `ESCALATION_ENABLED` is on, because
  escalation needs each segment's QA verdict to decide whether to retry.

## 3. Merge or gate the QA judges

Two of the three calls per segment are judges. Options, cheapest first:

- **Merge fluency + hallucination into one call.** They already receive the
  same source and target. One call instead of two, source+target sent once
  instead of twice, and 322 tokens of boilerplate become ~280. Halves judge
  spend for a prompt rewrite.
- **Do not judge what DeepL translated.** Simple segments were routed to DeepL
  precisely because they are simple.
- **Sample.** Judging 20% of segments still surfaces systemic problems; it
  will not catch a one-off. A quality decision, not a cost one.

## 4. Prompt caching - real, but NOT applicable as written

Verified live against OpenRouter, not read off a docs page.

    qwen3.7-plus + cache_control   write $0.000688 -> read $0.0000683   8.1x cheaper
    gpt-5.6-terra automatic        write $0.0021565 -> read $0.0002199   9.8x cheaper

Two findings that change the recommendation:

- **Qwen does not cache implicitly.** With a plain system string, a 1701-token
  prefix sent twice reported `cached_tokens: 0` both times and identical cost.
  It caches only with an explicit `cache_control: {"type": "ephemeral"}`
  breakpoint. `gpt-5.6-terra` caches automatically.
- **There is a minimum prefix size, and Transly is under it.** A ~229-token
  prefix sent twice reported `cached_tokens: 0, cache_write_tokens: 0` on both
  models. Transly's stable prefixes are 57 / 79 / 265 tokens, so caching would
  do **nothing** today.

Caching is therefore a *consequence* of section 2, not an alternative to it:
batching pushes the stable prefix over the threshold, and only then does the
8-10x read discount apply. Cache writes cost ~1.24x a normal input token, so
a prefix must be reused at least twice to break even - trivially true for a
book, false for a one-off segment.

## 5. Deduplicate identical segments

123 of 2156 sends (5%) are byte-identical repeats - running heads, formulae,
refrains. A content-hash lookup before dispatch removes them. Small, but it is
a dictionary and costs nothing to run.

Note this is *not* what `TranslationMemory` does: TM is a fuzzy pgvector
nearest-neighbour search that returns few-shot examples and still makes the
call. Exact-duplicate short-circuiting skips the call entirely.

## 6. Reasoning tokens - the largest single saving found

Measured on `qwen3.7-plus` translating one short Romanian sentence:

                          completion   reasoning   cost
    default                      102         100   $0.00014144
    reasoning {enabled: false}     6           0   $0.0000192     7.4x cheaper

**98% of the completion was reasoning** for a task with nothing to deliberate
about. Reasoning bills at the completion rate, 4x the prompt rate on that
model, so it is the most expensive class of token the pipeline buys.

Exposed as `REASONING_ENABLED`, and deliberately left defaulting to **True**.
Every per-pair score in `services/shared/models.py` was measured with
reasoning on; switching it off globally would silently invalidate the whole
routing table. The honest sequence is to re-run `run_quality` with it off,
compare, and flip the default if quality holds. That comparison is the single
highest-value eval left to run.

## 7. Bill what was actually charged (implemented)

`OpenRouterClient._estimate_cost` multiplied `prompt_tokens` by the full input
rate. Cached tokens still appear in `prompt_tokens` but bill at the read rate,
so once section 4's breakpoint starts hitting, the estimate over-states a
cached call by up to 10x. The client now prefers `usage.cost` - what
OpenRouter actually charged - and keeps the estimate only as a fallback for
responses without it, including the stub clients in tests.

## What is already right

- DeepL-first routing is the reason 98% of characters can avoid an LLM.
- `ESCALATION_ENABLED` defaults off, so QA-flagged segments are not silently
  re-translated on the strong tier.
- `TM_ROUTE_DOWN_THRESHOLD` forces the cheap tier when a close TM match exists.
- Measured in `services/shared/models.py`: on en->zh and en->fr the *cheap*
  model outscores the strong one, so escalating English-source segments is
  already known to spend money for no quality.
