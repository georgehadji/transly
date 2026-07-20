"""Terminology enforcement agent."""

import re

from services.worker.agents.base import QAAgent, QAFlag


class TerminologyAgent(QAAgent):
    name = "terminology"

    def check(
        self,
        source_text: str,
        target_text: str,
        source_lang: str,
        target_lang: str,
        glossary: list[dict] | None = None,
    ) -> list[QAFlag]:
        flags = []
        glossary = glossary or []

        for entry in glossary:
            source_term = entry.get("source_term", "")
            target_term = entry.get("target_term", "")
            if not source_term or not target_term:
                continue

            if re.search(rf"\b{re.escape(source_term)}\b", source_text, re.IGNORECASE):
                if not re.search(
                    rf"\b{re.escape(target_term)}\b", target_text, re.IGNORECASE
                ):
                    flags.append(
                        QAFlag(
                            agent=self.name,
                            severity="warning",
                            message=f"Glossary term '{source_term}' should map to '{target_term}'",
                        )
                    )

        return flags
