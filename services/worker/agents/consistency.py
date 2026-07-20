"""Consistency agent — basic length and script checks."""

from services.worker.agents.base import QAAgent, QAFlag


class ConsistencyAgent(QAAgent):
    name = "consistency"

    def check(
        self,
        source_text: str,
        target_text: str,
        source_lang: str,
        target_lang: str,
        glossary: list[dict] | None = None,
    ) -> list[QAFlag]:
        flags = []
        source_len = len(source_text.split())
        target_len = len(target_text.split()) if target_text else 0

        if source_len > 0 and target_len > 0:
            ratio = target_len / source_len
            if ratio < 0.3 or ratio > 3.0:
                flags.append(
                    QAFlag(
                        agent=self.name,
                        severity="warning",
                        message=f"Word count ratio ({ratio:.2f}) is suspicious",
                    )
                )

        # Check for preserved quotes
        source_quotes = source_text.count('"')
        target_quotes = target_text.count('"') if target_text else 0
        if source_quotes != target_quotes:
            flags.append(
                QAFlag(
                    agent=self.name,
                    severity="info",
                    message="Quote count differs between source and target",
                )
            )

        return flags
