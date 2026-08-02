"""Hallucination detection agent."""

from services.worker.agents.base import QAAgent, QAFlag, verdict
from services.worker.router.clients.openrouter import OpenRouterClient
from services.worker.router.prompts import _sanitize_user_text


class HallucinationAgent(QAAgent):
    name = "hallucination"

    def __init__(self, client: OpenRouterClient | None = None):
        self.client = client or OpenRouterClient()

    def check(
        self,
        source_text: str,
        target_text: str,
        source_lang: str,
        target_lang: str,
        glossary: list[dict] | None = None,
    ) -> list[QAFlag]:
        if not target_text:
            return []

        prompt = (
            "Does the translation add facts, names, numbers, or concepts not present in the source? "
            "Reply with exactly one word: YES or NO. Then list any added content.\n\n"
            f"Source: {_sanitize_user_text(source_text)}\n"
            f"Translation: {_sanitize_user_text(target_text)}\n\nAnswer:"
        )

        try:
            response = self.client.translate(
                model="openai/gpt-4o-mini",
                system_prompt="You are a careful fact-checker. Output only the requested format.",
                user_prompt=prompt,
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
