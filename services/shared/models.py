"""Single source of truth for model ids, provider endpoints, and pricing.

Nothing outside this module should name a model or an API URL. Model ids churn
- google/gemini-1.5-flash-latest was in the fallback chain until OpenRouter
started rejecting it outright - and when the same id is written in five files,
a deprecation is five separate silent breakages.

Secrets do not belong here. API keys live in services.shared.config.Settings,
which reads them from the environment.
"""

from dataclasses import dataclass

# --- Provider endpoints ------------------------------------------------------

OPENROUTER_CHAT_URL = "https://openrouter.ai/api/v1/chat/completions"
OPENROUTER_EMBEDDINGS_URL = "https://openrouter.ai/api/v1/embeddings"
OPENROUTER_RERANK_URL = "https://openrouter.ai/api/v1/rerank"

DEEPL_API_URL_FREE = "https://api-free.deepl.com/v2/translate"
DEEPL_API_URL_PRO = "https://api.deepl.com/v2/translate"


# --- Translation models ------------------------------------------------------

# Picked by blind scoring of real segments from the project's own books. A
# strong judge rated adequacy and fluency 1-5 without seeing which model
# produced which candidate; the mean of both is shown.
#
#   openai/gpt-5.6-terra   4.86
#   qwen/qwen3.7-max       4.43
#   qwen/qwen3.7-plus      4.43
#   openai/gpt-4o          4.07   <- previous strong
#   openai/gpt-4o-mini     3.00   <- previous cheap
#
# Both replacements beat what they replace, and the strong model is cheaper
# than the gpt-4o it supersedes.
#
# Measured on eight corpus-backed pairs of 50 real segments each (Greek
# Paisios, a Romanian prison memoir, an Arabic book, a Korean NT, an English
# Porphyrios volume). Mean of adequacy and fluency, blind-judged:
#
#          ro->el el->ko ko->en el->zh el->en ar->el en->zh en->ko   avg
#   max      4.65   4.61   4.70   4.61   4.69   4.38   4.70   4.56   4.61
#   terra    4.52   4.36   4.66   4.46   4.68   4.46   4.49   4.56   4.52
#   plus     4.49   4.49   4.57   4.56   4.49   4.22   4.73   4.42   4.50
#   sonnet-5 3.96   4.51   4.50   4.20   4.37   3.89   4.14   4.44   4.25
#
# Seven more pairs, adding qwen3.8-max as a candidate and dropping sonnet-5
# (worst of the four above, winner of nothing):
#
#          ro->ko ro->zh ro->sv ro->fr el->ar el->fr en->fr
#   3.8-max  4.46   4.44   4.39   4.39   4.44   4.44   4.60
#   max      4.61   4.56   4.58   4.71   4.49   4.57   4.66
#   terra    4.41   4.50   4.51   4.56   4.54   4.41   4.61
#   plus     4.47   4.38   4.28   4.55   4.38   4.42   4.73
#
# qwen3.8-max is NOT adopted anywhere. It wins none of the seven, costs more
# than qwen3.7-max (2.00/6.00 against 1.475/4.425), and - the disqualifying
# part - failed 18 of 350 requests, 5.1%, peaking at 6/50 on el->ar. That is
# the deepseek-v4-flash-0731 failure mode: a model that silently returns
# nothing some of the time is worse than a steadily mediocre one, because a
# retry hides it. It stays in MODEL_PRICING so the number is on record and
# nobody has to re-measure it to find out.
#
# qwen3.7-max now wins or ties 12 of 17 pairs, which is what keeps it the
# global default rather than any single pair's result.
#
# Maori (el->mi, en->mi) breaks the usual shape on both source languages:
# every model scores lower than on any other measured pair and the cheap
# default's fall-off is worse from English (3.25) than from Greek (3.84), so
# both are routes that override both tiers - see MODEL_ROUTES. en->mi was
# re-run after a harness bug (below) that first killed it at 10/50 on
# OpenRouter 402, and again at 30/50 on a malformed judge row; the second
# failure was real and would have hit any pair, not particular to Maori.
#
# qwen3.7-max wins or ties seven of eight and is cheaper per completion token
# than the gpt-5.6-terra it replaces (4.425 vs 6.00 per 1M). Promoting it to
# the global strong default is what let three per-pair routes be deleted
# rather than more added - see MODEL_ROUTES.
#
# The "cheap model wins on English-source pairs" result WAS TRUE AND IS NOT
# ANY MORE. It was measured with reasoning enabled. Re-measured on the four
# pairs below under the current reasoning-off default, mean of adequacy and
# fluency, 50 real segments each:
#
#            el->zh   el->ko   en->zh   en->ko
#   plus       4.55     4.57     4.72     4.63
#   max        4.86     4.69     4.78     4.80
#   strong-cheap +0.31   +0.12    +0.06    +0.17
#
# en->zh flipped from -0.03 to +0.06 and every pair now favours the strong
# tier, so the plan to stop escalating these pairs was dropped. Escalation
# earns its cost here.
#
# Turning reasoning off did not hurt any of the four - it helped, and helped
# the strong model most: max gained +0.25 on el->zh and +0.24 on en->ko while
# plus stayed flat. This also retires the open risk noted against
# REASONING_ENABLED, which had only ever been validated on ro->el.
#
# One caveat on reading the gaps: run_quality gives every model all 50
# segments, but production only sends the cheap tier the segments the
# complexity heuristic judged simple. The +0.31 on el->zh is the gap over the
# whole mix, not what the cheap tier costs on the easy text it actually gets.
TRANSLATION_MODEL_CHEAP = "qwen/qwen3.7-plus"
TRANSLATION_MODEL_STRONG = "qwen/qwen3.7-max"


@dataclass(frozen=True)
class ModelTier:
    """A (cheap, strong) pair for one language direction.

    Frozen because a tier is a value; immutability is the house style
    (TranslationStrategy is already frozen=True).
    """

    cheap: str
    strong: str


# A1: model ranking is not stable across language pairs - claude-sonnet-5 is
# fifth on the el/ar books and first on Korean - so two global constants cannot
# express routing. Unlisted pairs fall back to DEFAULT_TIER.
DEFAULT_TIER = ModelTier(
    cheap=TRANSLATION_MODEL_CHEAP,
    strong=TRANSLATION_MODEL_STRONG,
)

# Blind-judged over 50 real corpus segments per pair, mean of adequacy and
# fluency. Sources: a Romanian prison memoir, the Greek Paisios volume, and a
# Korean New Testament (the last is copyright IBS and therefore gitignored -
# see the datasets README to rebuild it).
#
# The full six-pair table lives above TRANSLATION_MODEL_STRONG. ar->el is the
# single pair the global default does not already serve best: gpt-5.6-terra
# 4.46 against qwen3.7-max 4.38, and the gap is all adequacy (4.64 vs 4.32),
# the axis that matters most when the judge reads the source script poorly.
#
# This table SHRANK rather than grew. ko->en, el->ko and ro->el each had an
# entry naming qwen3.7-max; promoting that model to the global default made
# all three byte-identical to DEFAULT_TIER, and a route that merely restates
# the default is just somewhere for the two to drift apart later.
#
# Why the mechanism stays worthwhile at a single entry:
#
# - claude-sonnet-5 is 2nd on el->ko and LAST on ro->el and ar->el. One model,
#   opposite verdicts by pair, which is the whole case for routing per pair.
# - upstage/solar-pro-3 is the only Korean-vendor model on OpenRouter and is
#   dramatically worst on Korean (3.47). Vendor nationality predicts nothing.
# - deepseek-v4-flash-0731 returns empty completions with
#   finish_reason='length' at random: it aborted an eval run outright, then
#   scored 50/50 clean on the retry. Intermittent silence is worse than a
#   steady low score, because a retry hides it. It was the cheap tier of the
#   old ko->en route.
# - z-ai/glm-5.2 placed last in both pairs it was measured on.
#
# en->zh and en->ko ARE measured and deliberately have no entry: the default
# already wins or ties both. en->ko is an exact tie between qwen3.7-max and
# gpt-5.6-terra at 4.56, and a route that picks a coin-flip winner is noise
# written down as a decision.
#
# A 10-sentence composed set ranked NOTHING at all - four models tied at
# exactly 5.00/5.00. Do not re-run any of this on toy data and conclude a pair
# is settled.
#
# All these pairs are DeepL-supported, so simple segments never reach these
# models - the tier only decides what happens to complex ones.
MODEL_ROUTES: dict[tuple[str, str], ModelTier] = {
    # Arabic, both directions. The only pairs of the fifteen measured where the
    # global default is not the best answer, and the effect is symmetric:
    # gpt-5.6-terra leads on adequacy in and out of Arabic (ar->el 4.64 vs
    # 4.32, el->ar 4.66 vs 4.36) while losing on fluency. For a script the
    # judge reads poorly, adequacy is the axis to buy.
    ("ar", "el"): ModelTier(
        cheap=TRANSLATION_MODEL_CHEAP,
        strong="openai/gpt-5.6-terra",
    ),
    ("el", "ar"): ModelTier(
        cheap=TRANSLATION_MODEL_CHEAP,
        strong="openai/gpt-5.6-terra",
    ),
    # el->mi   terra 4.29 | qwen3.7-max 4.17 | qwen3.7-plus 3.84 | sonnet 3.60
    # en->mi   terra 4.36 | qwen3.7-max 4.11 | sonnet 3.73        | plus 3.25
    #
    # en->mi was measured twice, independently. The second run scored terra
    # 4.41 | max 4.26 | sonnet 3.73 | plus 3.12 - same ranking, same verdict,
    # roughly +-0.15 on the individual means. That spread is what run-to-run
    # noise looks like on 50 segments, and it is worth more than either run
    # alone: the ordering here is reproducible, not a single sample.
    #
    # Both override BOTH tiers, because Maori is the only language where the
    # cheap default is not merely behind but bad in absolute terms - 3.25-3.84
    # against 4.2-4.7 everywhere else, WORSE into Maori from English than from
    # Greek. Every model scores lower here than on any other measured pair;
    # te reo Maori is genuinely low-resource, so the usual "cheap is close
    # enough for simple segments" assumption does not hold and even easy
    # segments get qwen3.7-max.
    ("el", "mi"): ModelTier(
        cheap="qwen/qwen3.7-max",
        strong="openai/gpt-5.6-terra",
    ),
    # en->mi's strong tier moved off terra on 2026-08-16. google/gemini-3.7-flash
    # was blind-judged against both the pair's actual route (terra) and the
    # global default (qwen3.7-max), 50 segments, mean of adequacy and fluency:
    #
    #   en->mi   gemini-3.7-flash 4.37 | terra 4.11 | qwen3.7-max 3.90
    #   el->mi   terra 4.08 | gemini-3.7-flash 4.03 | qwen3.7-max 3.79
    #
    # en->mi: +0.26 over terra, outside the +-0.15 run-to-run noise band
    # documented above - real signal, not noise. el->mi: +-0.05 either way,
    # inside that noise band, so it stays on terra rather than chase a
    # coin-flip. gemini-3.7-flash requires reasoning.enabled=true - the
    # client (services/worker/router/clients/openrouter.py) auto-retries with
    # it on when a model rejects reasoning.enabled=false, so this needed no
    # special-casing here.
    ("en", "mi"): ModelTier(
        cheap="qwen/qwen3.7-max",
        strong="google/gemini-3.7-flash",
    ),
}


def tier_for(source: str, target: str) -> ModelTier:
    """Return the (cheap, strong) model tier for a language direction."""
    return MODEL_ROUTES.get((source, target), DEFAULT_TIER)


# Tried in order after the model the classifier asked for. One vendor each, so
# a single provider outage cannot exhaust the chain.
#
# Two otherwise appealing models are deliberately absent. google/gemini-3.6-flash
# scored 1.57/5 on adequacy here: it answers with an annotated gloss that
# interleaves untranslated source instead of a clean translation.
# deepseek/deepseek-v4-flash returned a null completion on 3 of 7 translation
# requests, and a fallback that fails two times in five is not a fallback.
# qwen3.7-max led this list until it became TRANSLATION_MODEL_STRONG. A
# fallback identical to the model that just failed is not a fallback, so
# gpt-5.6-terra - second best over the six measured pairs, and the strong tier
# ar->el actually routes to - takes the first slot.
TRANSLATION_FALLBACK_MODELS = [
    "openai/gpt-5.6-terra",
    "anthropic/claude-sonnet-5",
    "openai/gpt-4o",
]


# --- Quality-assurance judges ------------------------------------------------

# gpt-4o-mini could not read Arabic source well enough to tell paraphrase from
# fabrication and produced 8 false positives out of 12 on a hand-labelled set.
# This model scored 0/12 while still catching every injected fabrication.
#
# deepseek-v4-flash also scored 0/12 and costs less, but was later seen
# returning null completions, and a judge that silently skips is worse than one
# that costs slightly more.
QA_JUDGE_MODEL = "qwen/qwen3.7-plus"


# --- Retrieval ---------------------------------------------------------------

# Changing this needs a migration and a re-embed of every translation memory row,
# even for a model of the same dimension: vectors from two models do not compare.
EMBEDDING_MODEL = "openai/text-embedding-3-small"

# Rerankers, tried in order. Every id was verified live against the /rerank
# endpoint. These do not appear in the /models chat listing, so absence there
# is not evidence that they do not exist.
#
# qwen/qwen3-reranker-8b added 2026-08-16 from its OpenRouter listing page,
# not yet verified against the live /rerank endpoint or blind-judged against
# the incumbents above - placed last until that happens.
RERANK_MODELS = [
    "cohere/rerank-4-fast",
    "cohere/rerank-4-pro",
    "voyageai/rerank-2.5-lite",
    "voyageai/rerank-2.5",
    "cohere/rerank-v3.5",
    "qwen/qwen3-reranker-8b",
]


# --- Pricing -----------------------------------------------------------------

# USD per 1M tokens, (prompt, completion). Used to attribute spend per segment.
# Keep in step with OpenRouter's published pricing.
MODEL_PRICING: dict[str, tuple[float, float]] = {
    "openai/gpt-5.6-terra": (1.00, 6.00),
    "openai/gpt-5.6-sol": (5.00, 30.00),
    "openai/gpt-5.6-luna": (0.10, 0.60),
    "openai/gpt-4o": (2.50, 10.00),
    "openai/gpt-4o-mini": (0.15, 0.60),
    "anthropic/claude-opus-5": (5.00, 25.00),
    "anthropic/claude-sonnet-5": (2.00, 10.00),
    "qwen/qwen3.8-max": (2.00, 6.00),
    "qwen/qwen3.7-max": (1.475, 4.425),
    "qwen/qwen3.7-plus": (0.32, 1.28),
    "qwen/qwen3.7-flash": (0.03, 0.13),
    "google/gemini-3.6-flash": (1.50, 7.50),
    "deepseek/deepseek-v4-flash-0731": (0.09, 0.18),
    # Added 2026-08-16, not yet blind-judged against any pair. Pricing pulled
    # live from each model's OpenRouter page; none are wired into
    # TRANSLATION_MODEL_CHEAP/STRONG, MODEL_ROUTES, TRANSLATION_FALLBACK_MODELS,
    # or QA_JUDGE_MODEL until that happens.
    "qwen/qwen3.8-27b": (0.40, 3.00),
    "qwen/qwen3.8-2.4t-a95b": (2.00, 6.00),
    "google/gemini-3.7-flash": (0.375, 1.875),
    "google/gemini-3.7-flash:batch": (0.1875, 0.9375),
    "deepseek/deepseek-v4-pro-0813": (0.435, 0.87),
    "x-ai/grok-4.6": (2.00, 6.00),
    # Tencent's Hy-MT2 translation-specialised family, added 2026-08-20 for
    # the 16 languages newly added to SUPPORTED_LANGUAGES (see constants.py).
    # Pricing supplied by the user from their OpenRouter dashboard rather than
    # fetched live - openrouter.ai is blocked by this session's egress policy.
    # Not yet wired into TRANSLATION_MODEL_CHEAP/STRONG, MODEL_ROUTES,
    # TRANSLATION_FALLBACK_MODELS, or QA_JUDGE_MODEL until blind-judged
    # against the incumbents the way every other route in this file was.
    "tencent/hy-mt2-1.8b": (0.044, 0.177),
    "tencent/hy-mt2-30b-a3b": (0.074, 0.295),
}

# Charged when a model is missing from the table, so an unknown model is never
# recorded as free.
FALLBACK_MODEL_PRICING = (5.00, 15.00)

# DeepL bills per source character rather than per token, so its cost has to be
# derived from the request. At the Pro rate of USD 25 per million characters:
# 2500 cents / 1e6 chars = 2.5 milli-cents per character.
DEEPL_MILLI_CENTS_PER_CHAR = 2.5
