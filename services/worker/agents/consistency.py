"""Consistency agent — length, quote, and untranslated-output checks."""

from services.shared.scripts import dominant_script_language, script_matches_language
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

        flags.extend(
            self._check_untranslated(source_text, target_text, source_lang, target_lang)
        )

        return flags

    @staticmethod
    def _check_untranslated(
        source_text: str,
        target_text: str,
        source_lang: str,
        target_lang: str,
    ) -> list[QAFlag]:
        """Deterministic, LLM-free detection of output that never got translated.

        The Arabic run produced three segments marked `translated` whose target
        text was still Arabic: the provider returned the source unchanged and
        nothing noticed. Two signals catch that without spending a judge call:

        1. Target identical to source. Only meaningful when the text carries
           letters (a pure number or punctuation segment is legitimately
           unchanged).
        2. Target still dominated by the *source* script while the target
           language uses a different script. Same-script pairs (en -> sv) can
           never fire this branch, which is what keeps it safe.
        """
        if not target_text:
            return []

        target = target_text.strip()
        source = source_text.strip()
        flags = []

        if target == source and dominant_script_language(source) is not None:
            flags.append(
                QAFlag(
                    agent="consistency",
                    severity="error",
                    message="Target text is identical to the source (untranslated)",
                )
            )
            return flags

        if source_lang and target_lang and source_lang.lower() != target_lang.lower():
            detected = dominant_script_language(target)
            if detected == source_lang.lower() and not script_matches_language(
                target, target_lang
            ):
                flags.append(
                    QAFlag(
                        agent="consistency",
                        severity="error",
                        message=(
                            "Target text is still in the source script "
                            f"({source_lang}) rather than {target_lang} (untranslated)"
                        ),
                    )
                )

        return flags
