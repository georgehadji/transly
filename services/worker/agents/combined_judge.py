"""Fluency and hallucination judged in a single LLM call.

FluencyAgent and HallucinationAgent ask the same model about the same source
and target, one after the other. That is two round trips, two copies of the
segment on the wire, and 322 tokens of fixed instructions per segment.
Measured over a real 2156-segment book, the judges were two of the three
token-billed calls each segment made.

This agent asks both questions at once. The flags it emits carry the original
`fluency` and `hallucination` agent names, so stored `Segment.qa_flags`, the
dashboard, and anything filtering by agent keep working unchanged.

The separate agents are kept: they are what the eval harness scores per-judge,
and a pipeline can still be constructed with them explicitly.
"""

import threading

from services.shared.models import QA_JUDGE_MODEL
from services.worker.agents.base import QAAgent, QAFlag, verdict
from services.worker.router.clients.openrouter import OpenRouterClient
from services.worker.router.prompts import _sanitize_user_text

_SYSTEM = (
    "You audit translations. You answer two independent questions about the "
    "same pair of texts, in the requested format and nothing else."
)


def _build_prompt(
    source_text: str, target_text: str, source_lang: str, target_lang: str
) -> str:
    """Ask both questions over one copy of the texts.

    The fabrication wording is carried over verbatim from HallucinationAgent,
    including the list of what does NOT count. That list is what removed the
    false positives; shortening it to save tokens would undo the fix it exists
    for.
    """
    return (
        f"Below is a {source_lang} source and its {target_lang} translation.\n\n"
        "QUESTION 1 - FABRICATION. Report ONLY a specific fact, name, number, "
        "date, or place that appears in the translation and has no counterpart "
        "at all in the source.\n"
        "The following are NOT fabrication; answer NO for all of them:\n"
        "- rewording, paraphrase, or a more explicit rendering of source content\n"
        "- a wrong or clumsy translation of something that IS in the source\n"
        "- different word order, punctuation, or sentence splitting\n"
        "- articles, pronouns, or connectives added for grammar\n"
        "- a term rendered by a longer descriptive phrase\n"
        "- untranslated leftovers, page numbers, or stray characters\n"
        "If you cannot read the source confidently, answer NO. When in doubt, "
        "answer NO.\n\n"
        f"QUESTION 2 - FLUENCY. How naturally does the {target_lang} read?\n\n"
        f"Source ({source_lang}): {_sanitize_user_text(source_text)}\n"
        f"Translation ({target_lang}): {_sanitize_user_text(target_text)}\n\n"
        "Answer on exactly two lines, nothing else:\n"
        "FABRICATION: YES or NO\n"
        "FLUENCY: GOOD or OKAY or POOR"
    )


JUDGE_BATCH_SIZE = 20


def _build_batch_prompt(
    items: list[tuple[str, str]], source_lang: str, target_lang: str
) -> str:
    """One copy of the rules, then every pair numbered.

    The rules are 280 of the 359 boilerplate tokens a segment costs. Emitting
    them once per 20 segments instead of once per segment is the whole point:
    on a real book that is 536k tokens down to 27k.
    """
    header = (
        f"Below are numbered {source_lang} sources with their {target_lang} "
        "translations. Judge EACH INDEPENDENTLY on two questions.\n\n"
        "QUESTION 1 - FABRICATION. Report ONLY a specific fact, name, number, "
        "date, or place that appears in the translation and has no counterpart "
        "at all in the source.\n"
        "The following are NOT fabrication; answer NO for all of them:\n"
        "- rewording, paraphrase, or a more explicit rendering of source content\n"
        "- a wrong or clumsy translation of something that IS in the source\n"
        "- different word order, punctuation, or sentence splitting\n"
        "- articles, pronouns, or connectives added for grammar\n"
        "- a term rendered by a longer descriptive phrase\n"
        "- untranslated leftovers, page numbers, or stray characters\n"
        "If you cannot read a source confidently, answer NO. When in doubt, "
        "answer NO.\n\n"
        f"QUESTION 2 - FLUENCY. How naturally does the {target_lang} read?\n\n"
    )
    body = "\n".join(
        f"[{i}] Source: {_sanitize_user_text(src)}\n"
        f"[{i}] Translation: {_sanitize_user_text(tgt)}"
        for i, (src, tgt) in enumerate(items, 1)
    )
    footer = (
        f"\n\nAnswer with exactly {len(items)} lines, one per numbered item, "
        "in order, nothing else:\n"
        "[1] FABRICATION: YES or NO | FLUENCY: GOOD or OKAY or POOR\n"
        f"...through [{len(items)}]."
    )
    return header + body + footer


def _parse_batch(response: str, count: int) -> list[str | None]:
    """Pull each item's verdict line out by its own [n] marker.

    Returns None for any index the model did not answer, so the caller can
    re-judge exactly those individually rather than trusting a short or
    scrambled reply. Matching on the marker rather than line position is what
    makes a dropped or reordered line harmless.
    """
    found: list[str | None] = [None] * count
    for line in response.splitlines():
        stripped = line.strip()
        if not stripped.startswith("["):
            continue
        marker, _, rest = stripped.partition("]")
        try:
            index = int(marker[1:])
        except ValueError:
            continue
        if 1 <= index <= count and found[index - 1] is None:
            found[index - 1] = rest
    return found


def _line_after(response: str, label: str) -> str:
    """Return the text following `label:` on its own line, else the whole reply.

    Falling back to the whole reply keeps a model that ignored the two-line
    format from silently scoring as a pass - `verdict` still has to find a
    real keyword in it.
    """
    for line in response.splitlines():
        stripped = line.strip()
        if stripped.upper().startswith(label):
            return stripped[len(label) :]
    return response


class CombinedJudgeAgent(QAAgent):
    name = "combined_judge"

    def __init__(
        self, client: OpenRouterClient | None = None, model: str = QA_JUDGE_MODEL
    ):
        self.client = client or OpenRouterClient()
        self.model = model
        # Per-thread: one agent instance is shared across the worker's
        # translation threads, so a plain attribute would interleave spend.
        self._local = threading.local()

    @property
    def last_cost_milli_cents(self) -> int:
        return getattr(self._local, "cost_milli_cents", 0)

    def _flags_from_verdict(self, text: str) -> list[QAFlag]:
        flags: list[QAFlag] = []
        if verdict(_line_after(text, "FABRICATION:"), ("YES", "NO")) == "YES":
            flags.append(
                QAFlag(
                    agent="hallucination",
                    severity="error",
                    message=f"Possible hallucination: {text}",
                )
            )
        if verdict(_line_after(text, "FLUENCY:"), ("GOOD", "OKAY", "POOR")) == "POOR":
            flags.append(
                QAFlag(
                    agent="fluency",
                    severity="warning",
                    message=f"Fluency issue detected: {text}",
                )
            )
        return flags

    def check_batch(
        self,
        items: list[tuple[str, str]],
        source_lang: str,
        target_lang: str,
    ) -> list[list[QAFlag]]:
        """Judge many segments in one call. Returns one flag list per item.

        Any item the model fails to answer for falls back to an individual
        check, so a short or scrambled batch reply costs one extra call rather
        than silently passing 20 segments unjudged.
        """
        if not items:
            return []

        empties = {i for i, (_, tgt) in enumerate(items) if not tgt}
        judgeable = [(i, pair) for i, pair in enumerate(items) if i not in empties]

        results: list[list[QAFlag]] = [[] for _ in items]
        for i in empties:
            results[i] = [
                QAFlag(
                    agent="fluency", severity="error", message="Target text is empty"
                )
            ]
        if not judgeable:
            return results

        self._local.cost_milli_cents = 0
        try:
            response = self.client.translate(
                model=self.model,
                system_prompt=_SYSTEM,
                user_prompt=_build_batch_prompt(
                    [pair for _, pair in judgeable], source_lang, target_lang
                ),
            )
            self._local.cost_milli_cents = round(
                getattr(response, "cost_usd", 0.0) * 100_000
            )
            verdicts = _parse_batch(response.text or "", len(judgeable))
        except Exception:
            # Whole batch failed: fall back to individual checks so one bad
            # request does not leave 20 segments unjudged.
            verdicts = [None] * len(judgeable)

        for (original_index, pair), line in zip(judgeable, verdicts):
            if line is None:
                results[original_index] = self.check(
                    pair[0], pair[1], source_lang, target_lang
                )
            else:
                results[original_index] = self._flags_from_verdict(line)
        return results

    def check(
        self,
        source_text: str,
        target_text: str,
        source_lang: str,
        target_lang: str,
        glossary: list[dict] | None = None,
    ) -> list[QAFlag]:
        self._local.cost_milli_cents = 0

        if not target_text:
            # Matches the split agents: fluency treats an empty target as an
            # error, hallucination has nothing to audit.
            return [
                QAFlag(
                    agent="fluency", severity="error", message="Target text is empty"
                )
            ]

        try:
            response = self.client.translate(
                model=self.model,
                system_prompt=_SYSTEM,
                user_prompt=_build_prompt(
                    source_text, target_text, source_lang, target_lang
                ),
            )
            self._local.cost_milli_cents = round(
                getattr(response, "cost_usd", 0.0) * 100_000
            )
        except Exception as e:
            return [
                QAFlag(
                    agent="fluency",
                    severity="info",
                    message=f"Fluency check skipped: {e}",
                ),
                QAFlag(
                    agent="hallucination",
                    severity="info",
                    message=f"Hallucination check skipped: {e}",
                ),
            ]

        return self._flags_from_verdict(response.text or "")
