"""Base QA agent interface."""

import re
from abc import ABC, abstractmethod
from collections.abc import Iterable
from dataclasses import dataclass

_WORD = re.compile(r"[A-Za-z]+")


def verdict(response: str, allowed: Iterable[str]) -> str | None:
    """Return the one-word verdict an LLM judge was asked for, else None.

    Judges are told to answer with a single word and then explain. Searching
    the whole reply for that word also matches it inside the explanation:
    "EYES" contains "YES", and "GOOD, not poor at all" contains "POOR". Both
    produce false flags. Comparing whole words and taking the first one that
    is actually a verdict avoids that, while still tolerating prefixes such
    as "Answer: YES".
    """
    if not response:
        return None

    allowed_upper = {word.upper() for word in allowed}
    for token in _WORD.findall(response):
        upper = token.upper()
        if upper in allowed_upper:
            return upper
    return None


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
