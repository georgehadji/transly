"""Prompt templates for LLM translation."""

import re

# Markers that could be used to hijack the instruction context.
_INJECTION_PATTERNS = [
    r"<\|(?:im_start|im_end|endoftext|system|user|assistant)\|>",
    r"\b(?:ignore previous instructions|system prompt|new instructions)\b",
    r"\$\{.*\}",
]


def _sanitize_user_text(text: str) -> str:
    """Remove known prompt-injection markers and delimiters from user text."""
    sanitized = text
    for pattern in _INJECTION_PATTERNS:
        sanitized = re.sub(pattern, "", sanitized, flags=re.IGNORECASE)
    # Collapse multiple newlines to avoid breaking delimiters.
    sanitized = re.sub(r"\n{3,}", "\n\n", sanitized)
    return sanitized.strip()


def _wrap_text(text: str) -> str:
    """Wrap user text in explicit delimiters so model knows the boundary."""
    return f"<SOURCE_TEXT>\n{_sanitize_user_text(text)}\n</SOURCE_TEXT>"


def build_translation_prompt(
    source_text: str,
    source_lang: str,
    target_lang: str,
    context: dict,
    glossary_terms: list[dict] | None = None,
    tm_examples: list[dict] | None = None,
) -> tuple[str, str]:
    """Return (system_prompt, user_prompt) for translation."""
    genre = context.get("genre", "general")
    tone = context.get("tone", "neutral")

    system = (
        f"You are an expert literary and technical translator from {source_lang} to {target_lang}. "
        f"Translate the text provided between <SOURCE_TEXT> and </SOURCE_TEXT> accurately, "
        f"preserving tone ({tone}), style, and formatting. "
        "Do not add explanations or notes. Output only the translation."
    )

    user_parts = [f"Genre: {genre}\nTone: {tone}\n"]

    if glossary_terms:
        user_parts.append("Use these terminology mappings:\n")
        for term in glossary_terms:
            user_parts.append(
                f"- {_sanitize_user_text(term['source'])} → {_sanitize_user_text(term['target'])}"
            )
        user_parts.append("")

    if tm_examples:
        user_parts.append("Follow the style of these similar examples:\n")
        for ex in tm_examples:
            user_parts.append(f"Source: {_sanitize_user_text(ex['source_text'])}")
            user_parts.append(
                f"Translation: {_sanitize_user_text(ex['target_text'])}\n"
            )
        user_parts.append("")

    user_parts.append(_wrap_text(source_text))
    user = "\n".join(user_parts)
    return system, user
