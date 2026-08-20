"""Fluency agent using a lightweight LLM judge."""

import threading

from services.shared.models import QA_JUDGE_MODEL
from services.worker.agents.base import QAAgent, QAFlag, verdict
from services.worker.router.clients.openrouter import OpenRouterClient
from services.worker.router.prompts import _sanitize_user_text


class FluencyAgent(QAAgent):
    name = "fluency"

    def __init__(
        self, client: OpenRouterClient | None = None, model: str = QA_JUDGE_MODEL
    ):
        self.client = client or OpenRouterClient()
        self.model = model
        # Per-thread: the agent is shared across the worker's translation
        # threads; see HallucinationAgent for why this is thread-local.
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
        # Reset first: the empty-target path below returns an error flag
        # without calling the judge, and a stale value from the previous
        # segment on this pool thread would otherwise be billed to this one.
        self._local.cost_milli_cents = 0
        if not target_text:
            return [
                QAFlag(
                    agent=self.name,
                    severity="error",
                    message="Target text is empty",
                )
            ]

        prompt = (
            f"Rate the fluency of this {target_lang} translation from {source_lang}. "
            "Reply with exactly one word: GOOD, OKAY, or POOR. Then a short reason.\n\n"
            f"Source: {_sanitize_user_text(source_text)}\n"
            f"Translation: {_sanitize_user_text(target_text)}\n\nRating:"
        )

        try:
            response = self.client.translate(
                model=self.model,
                system_prompt="You are a strict translation quality judge. Output only the requested format.",
                user_prompt=prompt,
            )
            # D1: attribute judge spend; stub clients report zero.
            self._local.cost_milli_cents = round(
                getattr(response, "cost_usd", 0.0) * 100_000
            )
            if verdict(response.text, ("GOOD", "OKAY", "POOR")) == "POOR":
                return [
                    QAFlag(
                        agent=self.name,
                        severity="warning",
                        message=f"Fluency issue detected: {response.text}",
                    )
                ]
        except Exception as e:
            return [
                QAFlag(
                    agent=self.name,
                    severity="info",
                    message=f"Fluency check skipped: {e}",
                )
            ]

        return []
