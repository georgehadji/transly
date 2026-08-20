"""Tests for the QA-driven escalation policy (A2)."""

from services.worker.agents.base import QAFlag
from services.worker.router.escalation import (
    EscalateOnQaError,
    NoEscalation,
    is_better_flags,
)
from services.worker.tasks.translate_document import translate_with_escalation


def _flag(severity: str, message: str = "x") -> QAFlag:
    return QAFlag(agent="test", severity=severity, message=message)


def _result(text: str, model: str, cost: int = 1):
    from services.worker.router.gateway import TranslationResult

    return TranslationResult(text=text, model=model, cost=cost)


def test_escalate_on_qa_error_fires_once_on_the_first_attempt():
    policy = EscalateOnQaError()
    assert policy.should_escalate([_flag("error")], attempt=0) is True
    # The policy only ever allows one retry: after the first escalation the
    # segment has already had its strong-tier chance.
    assert policy.should_escalate([_flag("error")], attempt=1) is False
    # Warnings alone do not warrant the cost of the strong tier.
    assert policy.should_escalate([_flag("warning")], attempt=0) is False


def test_no_escalation_is_the_safe_default():
    assert NoEscalation().should_escalate([_flag("error")], attempt=0) is False


def test_escalation_makes_exactly_two_translate_calls_on_an_error_flag():
    """A2 integration: with an error flag the flow retranslates on the strong
    tier; without one it translates once."""
    calls: list[str] = []

    def run_translate(model: str):
        calls.append(model)
        return _result("text", model)

    def run_qa(result):
        if result.model == "cheap-model":
            return [_flag("error")], 10
        return [], 20

    result, flags, qa_cost, meta = translate_with_escalation(
        run_translate=run_translate,
        run_qa=run_qa,
        policy=EscalateOnQaError(),
        strong_model="strong-model",
        initial_model="cheap-model",
    )
    assert calls == ["cheap-model", "strong-model"]
    assert meta["escalated"] is True
    # Both model ids, no duplication regardless of which result was kept.
    assert meta["models_used"] == ["cheap-model", "strong-model"]
    # The escalated (clean) result wins over the error-flagged cheap one.
    assert result.model == "strong-model"
    assert flags == []
    # Both QA runs are billed: 10 (cheap) + 20 (strong).
    assert qa_cost == 30


def test_no_escalation_when_qa_is_clean():
    calls: list[str] = []

    def run_translate(model: str):
        calls.append(model)
        return _result("text", model)

    def run_qa(result):
        return [], 10

    result, flags, qa_cost, meta = translate_with_escalation(
        run_translate=run_translate,
        run_qa=run_qa,
        policy=EscalateOnQaError(),
        strong_model="strong-model",
        initial_model="cheap-model",
    )
    assert calls == ["cheap-model"]
    assert meta["escalated"] is False
    assert result.model == "cheap-model"


def test_escalated_result_is_discarded_when_not_better():
    """'Keep the better result': if the strong tier also errs, the original is
    kept and both models are still recorded."""

    def run_translate(model: str):
        return _result("text", model)

    def run_qa(result):
        if result.model == "cheap-model":
            return [_flag("error", "cheap error")], 10
        return [_flag("error", "strong error")], 20

    result, flags, qa_cost, meta = translate_with_escalation(
        run_translate=run_translate,
        run_qa=run_qa,
        policy=EscalateOnQaError(),
        strong_model="strong-model",
        initial_model="cheap-model",
    )
    assert result.model == "cheap-model"
    assert meta["escalated"] is True
    assert meta["models_used"] == ["cheap-model", "strong-model"]


def test_is_better_flags_counts_errors_then_warnings():
    assert is_better_flags([], [_flag("error")])
    assert is_better_flags([_flag("warning")], [_flag("error")])
    assert not is_better_flags([_flag("error")], [_flag("warning")])
    assert not is_better_flags([_flag("warning")], [_flag("warning")])
