"""Write the TypeScript copy of the language constants.

Run from the repo root: python -m services.shared.generate_language_ts
"""

import json
from pathlib import Path

from services.shared.constants import LANGUAGE_LABELS, RTL_LANGUAGES

TYPES = Path(__file__).resolve().parents[2].joinpath("packages", "shared", "src", "types")
OUTPUT = TYPES / "languages.generated.ts"


def render() -> str:
    def literal(value: object) -> str:
        return json.dumps(value, ensure_ascii=False, indent=2)

    return f"""// DO NOT EDIT. Generated from services/shared/constants.py by
// python -m services.shared.generate_language_ts

export const SUPPORTED_LANGUAGES = {literal(list(LANGUAGE_LABELS))} as const;

export type SupportedLanguage = (typeof SUPPORTED_LANGUAGES)[number];

export const LANGUAGE_LABELS: Record<SupportedLanguage, string> = {literal(LANGUAGE_LABELS)};

export const RTL_LANGUAGES: readonly SupportedLanguage[] = {literal(sorted(RTL_LANGUAGES))};
"""


if __name__ == "__main__":
    OUTPUT.write_text(render(), encoding="utf-8", newline="\n")
