"""Factory for selecting the right parser."""

from services.worker.parsers.base import DocumentAST, DocumentParser
from services.worker.parsers.docx_parser import DocxParser
from services.worker.parsers.pdf_parser import PdfParser


class ParserFactory:
    _parsers: list[DocumentParser] = [DocxParser(), PdfParser()]

    @classmethod
    def get_parser(cls, file_path: str) -> DocumentParser:
        for parser in cls._parsers:
            if parser.supports(file_path):
                return parser
        raise ValueError(f"No parser available for file: {file_path}")

    @classmethod
    def parse(cls, file_path: str) -> DocumentAST:
        parser = cls.get_parser(file_path)
        return parser.parse(file_path)
