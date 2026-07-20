"""Base QA agent interface."""

from abc import ABC, abstractmethod
from dataclasses import dataclass


@dataclass
class QAFlag:
    agent: str
    severity: str  # "info", "warning", "error"
    message: str


class QAAgent(ABC):
    name: str = "base"

    @abstractmethod
    def check(
        self,
        source_text: str,
        target_text: str,
        source_lang: str,
        target_lang: str,
        glossary: list[dict] | None = None,
    ) -> list[QAFlag]:
        raise NotImplementedError
