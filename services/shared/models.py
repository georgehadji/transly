"""Single source of truth for model ids, provider endpoints, and pricing.

Nothing outside this module should name a model or an API URL. Model ids churn
- google/gemini-1.5-flash-latest was in the fallback chain until OpenRouter
started rejecting it outright - and when the same id is written in five files,
a deprecation is five separate silent breakages.

Secrets do not belong here. API keys live in services.api.config.Settings,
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
TRANSLATION_MODEL_CHEAP = "qwen/qwen3.7-plus"
TRANSLATION_MODEL_STRONG = "openai/gpt-5.6-terra"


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

# ro->el, blind-judged over 50 real segments from a Romanian prison memoir
# (services/worker/evals/datasets/ro_el_quality.jsonl). Mean of adequacy and
# fluency:
#
#   qwen3.7-max 4.65 | gpt-5.6-terra 4.52 | qwen3.7-plus 4.49
#   claude-sonnet-5 3.96
#
# Two things here are worth more than the ranking. claude-sonnet-5 is 0.69
# below the top and drops to 3.80 on fluency alone - it is a bad fit for this
# pair, not merely a weaker one. And the cheap default (4.49) is level with the
# strong default (4.52), so escalating a hard Romanian segment to the current
# strong tier buys nothing; switching the strong tier to qwen3.7-max does.
#
# The margin over gpt-5.6-terra is 0.13, which is modest, but it holds on both
# axes independently and qwen3.7-max is cheaper per completion token, so the
# route costs nothing to take.
#
# An earlier attempt on 10 composed sentences ranked NOTHING: four models tied
# at exactly 5.00/5.00. Short clean prose is unable to separate models at this
# level. Do not re-run this on toy data and conclude the pair is settled.
#
# el->zh got no entry: on 14 segments the spread was ~0.2, inside the noise,
# and DEFAULT_TIER already holds the top scorer (gpt-5.6-terra 4.86, then
# qwen3.7-plus 4.75). It needs the same corpus treatment once a Chinese
# document exists. z-ai/glm-5.2 placed last in both pairs measured so far.
#
# Both pairs are DeepL-supported, so simple segments never reach these models
# at all - the tier only decides what happens to complex ones.
MODEL_ROUTES: dict[tuple[str, str], ModelTier] = {
    ("ko", "en"): ModelTier(
        cheap="deepseek/deepseek-v4-flash-0731",
        strong="anthropic/claude-sonnet-5",
    ),
    ("ro", "el"): ModelTier(
        cheap=TRANSLATION_MODEL_CHEAP,
        strong="qwen/qwen3.7-max",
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
TRANSLATION_FALLBACK_MODELS = [
    "qwen/qwen3.7-max",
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

EMBEDDING_MODEL = "openai/text-embedding-3-small"

# Rerankers, tried in order. Every id was verified live against the /rerank
# endpoint. These do not appear in the /models chat listing, so absence there
# is not evidence that they do not exist.
RERANK_MODELS = [
    "cohere/rerank-4-fast",
    "cohere/rerank-4-pro",
    "voyageai/rerank-2.5-lite",
    "voyageai/rerank-2.5",
    "cohere/rerank-v3.5",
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
    "qwen/qwen3.7-max": (1.475, 4.425),
    "qwen/qwen3.7-plus": (0.32, 1.28),
    "qwen/qwen3.7-flash": (0.03, 0.13),
    "google/gemini-3.6-flash": (1.50, 7.50),
    "deepseek/deepseek-v4-flash-0731": (0.09, 0.18),
}

# Charged when a model is missing from the table, so an unknown model is never
# recorded as free.
FALLBACK_MODEL_PRICING = (5.00, 15.00)

# DeepL bills per source character rather than per token, so its cost has to be
# derived from the request. At the Pro rate of USD 25 per million characters:
# 2500 cents / 1e6 chars = 2.5 milli-cents per character.
DEEPL_MILLI_CENTS_PER_CHAR = 2.5
