"""Base parser interface."""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any


@dataclass
class Paragraph:
    text: str
    style: str = "body"
    index: int = 0
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class Chapter:
    title: str | None = None
    index: int = 0
    paragraphs: list[Paragraph] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class DocumentAST:
    title: str | None = None
    chapters: list[Chapter] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)


class DocumentParser(ABC):
    @abstractmethod
    def parse(self, file_path: str) -> DocumentAST:
        """Parse a file and return the document AST."""
        raise NotImplementedError

    @abstractmethod
    def supports(self, file_path: str) -> bool:
        """Return True if this parser can handle the file."""
        raise NotImplementedError
