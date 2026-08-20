"""Escalation policy: retry QA-flagged segments on the strong tier.

The classifier decides the tier *before* translating, from length and layout
proxies that are not measures of difficulty. QA produces a real quality signal
after the fact, and before this policy nothing consumed it - a `qa_flagged`
segment was handed to a human, never retried.

Structural typing (Protocol) keeps the policy a plain object with no import
coupling, matching how QAAgent implementations are swapped in tests.
"""

from typing import Protocol

from services.worker.agents.base import QAFlag


class EscalationPolicy(Protocol):
    def should_escalate(self, flags: list[QAFlag], attempt: int) -> bool: ...


class EscalateOnQaError:
    """Retry once on the strong tier when QA reports a real defect."""

    def should_escalate(self, flags: list[QAFlag], attempt: int) -> bool:
        return attempt == 0 and any(f.severity == "error" for f in flags)


class NoEscalation:
    """Default. A2 is gated behind the escalation_enabled setting until the
    eval harness measures per-pair false-positive rates: against the old
    hallucination agent, 71% of Arabic segments carried a spurious error flag,
    so escalation would have cost more than routing everything strong."""

    def should_escalate(self, flags: list[QAFlag], attempt: int) -> bool:
        return False


def is_better_flags(candidate: list[QAFlag], current: list[QAFlag]) -> bool:
    """Is `candidate` a better QA result than `current`?

    Fewer errors first, then fewer warnings; a tie keeps the incumbent so the
    escalated strong-tier result only wins when it actually earns it.
    """

    def score(flags: list[QAFlag]) -> tuple[int, int]:
        return (
            sum(1 for f in flags if f.severity == "error"),
            sum(1 for f in flags if f.severity == "warning"),
        )

    return score(candidate) < score(current)
