"""Fluency agent using a lightweight LLM judge."""

from services.shared.models import QA_JUDGE_MODEL
from services.worker.agents.base import QAAgent, QAFlag, verdict
from services.worker.router.clients.openrouter import OpenRouterClient
from services.worker.router.prompts import _sanitize_user_text


class FluencyAgent(QAAgent):
    name = "fluency"

    def __init__(self, client: OpenRouterClient | None = None, model: str = QA_JUDGE_MODEL):
        self.client = client or OpenRouterClient()
        self.model = model

    def check(
        self,
        source_text: str,
        target_text: str,
        source_lang: str,
        target_lang: str,
        glossary: list[dict] | None = None,
    ) -> list[QAFlag]:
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
