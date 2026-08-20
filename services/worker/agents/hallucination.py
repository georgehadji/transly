"""Hallucination detection agent."""

import threading

from services.shared.models import QA_JUDGE_MODEL
from services.worker.agents.base import QAAgent, QAFlag, verdict
from services.worker.router.clients.openrouter import OpenRouterClient
from services.worker.router.prompts import _sanitize_user_text

# Defined in services.shared.models, along with why this model was chosen.
JUDGE_MODEL = QA_JUDGE_MODEL

_SYSTEM = (
    "You audit translations for fabricated content. You are not judging "
    "translation quality. Answer in the requested format and nothing else."
)


def _build_prompt(
    source_text: str, target_text: str, source_lang: str, target_lang: str
) -> str:
    """Ask only about invented content, and spell out what does not count.

    The earlier prompt asked whether the translation "adds facts, names,
    numbers, or concepts", which a judge reads as an invitation to list
    everything it cannot line up word-for-word across two scripts. Naming the
    exclusions, and saying to answer NO when the source is unreadable, is what
    removed the false positives.
    """
    return (
        f"The text below is a {source_lang} source and its {target_lang} translation.\n\n"
        "Report ONLY fabrication: a specific fact, name, number, date, or place "
        "that appears in the translation and has no counterpart at all in the "
        "source.\n\n"
        "The following are NOT fabrication; answer NO for all of them:\n"
        "- rewording, paraphrase, or a more explicit rendering of source content\n"
        "- a wrong or clumsy translation of something that IS in the source\n"
        "- different word order, punctuation, or sentence splitting\n"
        "- articles, pronouns, or connectives added for grammar\n"
        "- a term rendered by a longer descriptive phrase\n"
        "- untranslated leftovers, page numbers, or stray characters\n\n"
        "The source may be a fragment or awkwardly extracted. If you cannot "
        "read it confidently, answer NO. When in doubt, answer NO.\n\n"
        f"Source ({source_lang}): {_sanitize_user_text(source_text)}\n"
        f"Translation ({target_lang}): {_sanitize_user_text(target_text)}\n\n"
        "Answer with exactly one word, YES or NO. If YES, add one line naming "
        "the fabricated item and why the source cannot support it.\n\nAnswer:"
    )


class HallucinationAgent(QAAgent):
    name = "hallucination"

    def __init__(
        self, client: OpenRouterClient | None = None, model: str = JUDGE_MODEL
    ):
        self.client = client or OpenRouterClient()
        self.model = model
        # Per-thread: the agent instance is shared across the worker's
        # translation threads, and two threads writing a plain attribute
        # would interleave and attribute each other's judge spend.
        self._local = threading.local()

    @property
    def last_cost_milli_cents(self) -> int:
        return getattr(self._local, "cost_milli_cents", 0)

    def check(
        self,
        source_text: str,
        target_text: str,
        source_lang: str,
        target_lang: str,
        glossary: list[dict] | None = None,
    ) -> list[QAFlag]:
        # Reset first: the early-return paths below never call the judge, and
        # a stale value from the previous segment on this pool thread would
        # otherwise be billed to this one.
        self._local.cost_milli_cents = 0
        if not target_text:
            return []

        try:
            response = self.client.translate(
                model=self.model,
                system_prompt=_SYSTEM,
                user_prompt=_build_prompt(
                    source_text, target_text, source_lang, target_lang
                ),
            )
            # D1: attribute judge spend. Stub clients in tests return replies
            # without cost_usd, which read as zero.
            self._local.cost_milli_cents = round(
                getattr(response, "cost_usd", 0.0) * 100_000
            )
            if verdict(response.text, ("YES", "NO")) == "YES":
                return [
                    QAFlag(
                        agent=self.name,
                        severity="error",
                        message=f"Possible hallucination: {response.text}",
                    )
                ]
        except Exception as e:
            return [
                QAFlag(
                    agent=self.name,
                    severity="info",
                    message=f"Hallucination check skipped: {e}",
                )
            ]

        return []
