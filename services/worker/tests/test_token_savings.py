"""Guards for the token-consumption work in docs/research/token-consumption.md.

Each test pins a saving that is easy to undo by accident: a prompt that stops
being cacheable, a judge that goes back to two calls, a page number that starts
costing three round trips again.
"""

import pytest

from services.shared.scripts import has_letters
from services.worker.agents.base import QAFlag
from services.worker.agents.combined_judge import CombinedJudgeAgent, _line_after
from services.worker.agents.pipeline import QAPipeline
from services.worker.router.clients.openrouter import _cacheable_system_message


class _StubClient:
    """Records how many calls were made and what was asked."""

    def __init__(self, reply: str, cost_usd: float = 0.0):
        self.reply = reply
        self.cost_usd = cost_usd
        self.calls = 0
        self.prompts: list[str] = []

    def translate(self, model, system_prompt, user_prompt, **kwargs):
        self.calls += 1
        self.prompts.append(user_prompt)

        class _R:
            text = self.reply
            cost_usd = self.cost_usd

        return _R()


# --- skipping segments with no letters ---------------------------------------


@pytest.mark.parametrize("text", ["2", ".", "  -  ", "13", "...", "— 42 —"])
def test_segments_without_letters_are_not_translatable(text):
    """11% of a real book is page numbers and rule lines. Each was costing an
    embedding, a rerank, a translation and two judge calls."""
    assert not has_letters(text)


@pytest.mark.parametrize(
    "text",
    ["2 pagini", "Α", "文", "한", "Ω 3", "a"],
)
def test_segments_with_any_letter_are_translatable(text):
    assert has_letters(text)


# --- one judge call instead of two -------------------------------------------


def test_combined_judge_makes_a_single_call():
    client = _StubClient("FABRICATION: NO\nFLUENCY: GOOD")
    agent = CombinedJudgeAgent(client=client)
    agent.check("source", "target", "el", "en")
    assert client.calls == 1


def test_combined_judge_sends_the_texts_once_each():
    """The saving is not just the round trip: the split agents each carried
    their own copy of source and target."""
    client = _StubClient("FABRICATION: NO\nFLUENCY: GOOD")
    CombinedJudgeAgent(client=client).check("SRCTEXT", "TGTTEXT", "el", "en")
    prompt = client.prompts[0]
    assert prompt.count("SRCTEXT") == 1
    assert prompt.count("TGTTEXT") == 1


def test_combined_judge_flags_carry_the_original_agent_names():
    """Stored qa_flags and the dashboard filter by agent name, so merging the
    two calls must not rename what they report."""
    client = _StubClient("FABRICATION: YES\nFLUENCY: POOR")
    flags = CombinedJudgeAgent(client=client).check("s", "t", "el", "en")
    assert {f.agent for f in flags} == {"hallucination", "fluency"}
    assert {f.severity for f in flags} == {"error", "warning"}


def test_combined_judge_passes_clean_output():
    client = _StubClient("FABRICATION: NO\nFLUENCY: GOOD")
    assert CombinedJudgeAgent(client=client).check("s", "t", "el", "en") == []


def test_combined_judge_reads_each_verdict_from_its_own_line():
    """A NO on one question must not be read as the answer to the other."""
    client = _StubClient("FABRICATION: NO\nFLUENCY: POOR")
    flags = CombinedJudgeAgent(client=client).check("s", "t", "el", "en")
    assert [f.agent for f in flags] == ["fluency"]


def test_combined_judge_ignores_verdict_words_in_the_explanation():
    """Carries over the substring bug the split agents were fixed for: a
    fluency line reading "GOOD, not poor at all" must not flag POOR."""
    client = _StubClient("FABRICATION: NO\nFLUENCY: GOOD, not poor at all")
    assert CombinedJudgeAgent(client=client).check("s", "t", "el", "en") == []


def test_combined_judge_reports_both_agents_when_the_call_fails():
    class _Boom:
        def translate(self, **kwargs):
            raise RuntimeError("provider down")

    flags = CombinedJudgeAgent(client=_Boom()).check("s", "t", "el", "en")
    assert {f.agent for f in flags} == {"hallucination", "fluency"}
    assert all(f.severity == "info" for f in flags)


def test_combined_judge_treats_an_empty_target_as_an_error():
    client = _StubClient("unused")
    flags = CombinedJudgeAgent(client=client).check("s", "", "el", "en")
    assert client.calls == 0
    assert flags == [
        QAFlag(agent="fluency", severity="error", message="Target text is empty")
    ]


def test_line_after_falls_back_to_the_whole_reply():
    """A model that ignores the two-line format must not silently pass: the
    fallback hands the whole reply to `verdict`, which still needs a keyword."""
    assert _line_after("YES it fabricates", "FABRICATION:") == "YES it fabricates"


def test_default_pipeline_makes_one_judge_call_not_two():
    """The default agent set is what production runs; the saving is lost if it
    drifts back to two LLM judges."""
    from services.worker.agents.combined_judge import CombinedJudgeAgent as CJA

    agents = QAPipeline().agents
    llm_judges = [a for a in agents if isinstance(a, CJA)]
    assert len(llm_judges) == 1
    names = {type(a).__name__ for a in agents}
    assert "FluencyAgent" not in names
    assert "HallucinationAgent" not in names


# --- prompt caching -----------------------------------------------------------


def test_system_message_carries_a_cache_breakpoint():
    """Qwen does not cache implicitly - verified, a repeated 1701-token plain
    string reported cached_tokens 0 twice. The breakpoint is what makes the
    8x read discount available."""
    message = _cacheable_system_message("some system prompt")
    assert message["role"] == "system"
    block = message["content"][0]
    assert block["text"] == "some system prompt"
    assert block["cache_control"] == {"type": "ephemeral"}


# --- batched judge ------------------------------------------------------------


def test_batch_judge_makes_one_call_for_many_segments():
    """The judge's 280 fixed tokens are the bulk of per-segment boilerplate.
    Sending them once per batch is the entire saving."""
    client = _StubClient(
        "\n".join(f"[{i}] FABRICATION: NO | FLUENCY: GOOD" for i in range(1, 6))
    )
    agent = CombinedJudgeAgent(client=client)
    results = agent.check_batch([("s", "t")] * 5, "el", "zh")
    assert client.calls == 1
    assert results == [[], [], [], [], []]


def test_batch_judge_sends_the_rules_once_not_per_segment():
    client = _StubClient(
        "\n".join(f"[{i}] FABRICATION: NO | FLUENCY: GOOD" for i in range(1, 4))
    )
    CombinedJudgeAgent(client=client).check_batch([("s", "t")] * 3, "el", "zh")
    assert client.prompts[0].count("NOT fabrication") == 1


def test_batch_judge_matches_verdicts_by_marker_not_position():
    """A reordered reply must not attach one segment's verdict to another."""
    client = _StubClient(
        "[2] FABRICATION: YES | FLUENCY: GOOD\n[1] FABRICATION: NO | FLUENCY: GOOD"
    )
    results = CombinedJudgeAgent(client=client).check_batch(
        [("a", "a"), ("b", "b")], "el", "zh"
    )
    assert results[0] == []
    assert [f.agent for f in results[1]] == ["hallucination"]


def test_batch_judge_falls_back_for_items_the_model_skipped():
    """A short reply must cost one extra call per missing item, not silently
    pass unjudged segments."""

    class _Partial:
        def __init__(self):
            self.calls = 0

        def translate(self, model, system_prompt, user_prompt, **kwargs):
            self.calls += 1
            reply = (
                "[1] FABRICATION: NO | FLUENCY: GOOD"
                if self.calls == 1
                else "FABRICATION: NO\nFLUENCY: POOR"
            )

            class _R:
                text = reply
                cost_usd = 0.0

            return _R()

    client = _Partial()
    results = CombinedJudgeAgent(client=client).check_batch(
        [("a", "a"), ("b", "b")], "el", "zh"
    )
    assert client.calls == 2, "the unanswered item must be re-judged individually"
    assert results[0] == []
    assert [f.agent for f in results[1]] == ["fluency"]


def test_batch_judge_falls_back_when_the_whole_call_fails():
    class _Boom:
        def __init__(self):
            self.calls = 0

        def translate(self, **kwargs):
            self.calls += 1
            raise RuntimeError("provider down")

    client = _Boom()
    results = CombinedJudgeAgent(client=client).check_batch(
        [("a", "a")] * 2, "el", "zh"
    )
    assert client.calls == 3
    assert all(f.severity == "info" for flags in results for f in flags)


def test_batch_judge_handles_empty_targets_without_calling_the_model():
    client = _StubClient("[1] FABRICATION: NO | FLUENCY: GOOD")
    results = CombinedJudgeAgent(client=client).check_batch(
        [("a", ""), ("b", "translated")], "el", "zh"
    )
    assert results[0][0].severity == "error"
    assert client.prompts[0].count("[1]") >= 1
