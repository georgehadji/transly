"""Tests for QA agents."""

from dataclasses import dataclass

from services.worker.agents.base import QAAgent, verdict
from services.worker.agents.consistency import ConsistencyAgent
from services.worker.agents.fluency import FluencyAgent
from services.worker.agents.hallucination import HallucinationAgent
from services.worker.agents.terminology import TerminologyAgent


@dataclass
class _Reply:
    text: str
    cost_usd: float = 0.0


class _StubClient:
    """Stands in for OpenRouterClient, returning a canned judge reply."""

    def __init__(self, text: str, cost_usd: float = 0.0):
        self._text = text
        self._cost_usd = cost_usd

    def translate(self, model, system_prompt, user_prompt):
        return _Reply(self._text, self._cost_usd)


def test_terminology_agent_detects_missing_term():
    agent = TerminologyAgent()
    flags = agent.check(
        source_text="The philosopher Aristotle wrote many books.",
        target_text="Ο φιλόσοφος έγραψε πολλά βιβλία.",
        source_lang="en",
        target_lang="el",
        glossary=[{"source_term": "Aristotle", "target_term": "Αριστοτέλης"}],
    )
    assert len(flags) == 1
    assert flags[0].agent == "terminology"


def test_terminology_agent_passes_when_term_present():
    agent = TerminologyAgent()
    flags = agent.check(
        source_text="The philosopher Aristotle wrote many books.",
        target_text="Ο φιλόσοφος Αριστοτέλης έγραψε πολλά βιβλία.",
        source_lang="en",
        target_lang="el",
        glossary=[{"source_term": "Aristotle", "target_term": "Αριστοτέλης"}],
    )
    assert len(flags) == 0


def test_verdict_reads_the_first_word_not_a_substring():
    assert verdict("YES. Added content: 'Reproduction'", ("YES", "NO")) == "YES"
    assert verdict("NO, nothing was added.", ("YES", "NO")) == "NO"
    # "EYES" contains "YES" but is not the verdict.
    assert verdict("NO. The eyes are described in both.", ("YES", "NO")) == "NO"
    assert verdict("Answer: YES", ("YES", "NO")) == "YES"
    assert verdict("", ("YES", "NO")) is None
    assert verdict("The model refused to answer.", ("YES", "NO")) is None


def test_hallucination_agent_ignores_yes_inside_other_words():
    agent = HallucinationAgent(
        client=_StubClient("NO. Both source and translation mention her eyes.")
    )
    flags = agent.check("Τα μάτια της.", "Her eyes.", "el", "en")
    assert flags == []


def test_hallucination_agent_does_not_flag_paraphrase():
    # The failure that made this agent unusable: a faithful but reworded
    # translation reported as invented content.
    agent = HallucinationAgent(
        client=_StubClient('NO. "crown of divine wisdom" is present in the source.')
    )
    flags = agent.check(
        "تاجُ الحكمة الإلهيّة", "Το στέμμα της θείας σοφίας", "ar", "el"
    )
    assert flags == []


def test_hallucination_agent_flags_a_real_yes():
    agent = HallucinationAgent(client=_StubClient('YES. Added content: "Athens"'))
    flags = agent.check("Ήρθε.", "He came to Athens.", "el", "en")
    assert len(flags) == 1
    assert flags[0].severity == "error"


def test_fluency_agent_ignores_poor_inside_the_explanation():
    agent = FluencyAgent(client=_StubClient("GOOD. Reads naturally, not poor at all."))
    flags = agent.check("Καλημέρα.", "Good morning.", "el", "en")
    assert flags == []


def test_fluency_agent_flags_a_real_poor():
    agent = FluencyAgent(client=_StubClient("POOR. Repetitive and unnatural."))
    flags = agent.check("Καλημέρα.", "Good good good.", "el", "en")
    assert len(flags) == 1
    assert flags[0].severity == "warning"


def test_consistency_agent_detects_length_mismatch():
    agent = ConsistencyAgent()
    flags = agent.check(
        source_text="One two three four five six seven eight.",
        target_text="1",
        source_lang="en",
        target_lang="el",
    )
    assert any("ratio" in f.message for f in flags)


def test_consistency_agent_flags_unchanged_arabic_output():
    """C1 regression: three Arabic paragraphs were marked `translated` while
    the target text was still Arabic; nothing noticed."""
    agent = ConsistencyAgent()
    flags = agent.check(
        source_text="قال الشيخُ إنَّ الرّومَ أهلُ كتاب.",
        target_text="قال الشيخُ إنَّ الرّومَ أهلُ كتاب.",
        source_lang="ar",
        target_lang="el",
    )
    assert any(f.severity == "error" and "untranslated" in f.message for f in flags)


def test_consistency_agent_flags_target_still_in_source_script():
    agent = ConsistencyAgent()
    # Greek source returned unchanged to English.
    flags = agent.check(
        source_text="Ὁ ἥλιος δὲν θὰ δύσει.",
        target_text="Ὁ ἥλιος δὲν θὰ δύσει.",
        source_lang="el",
        target_lang="en",
    )
    assert any(f.severity == "error" and "untranslated" in f.message for f in flags)

    # Provider answered with source text but the caller changed the wording
    # slightly, so the equality check misses it and the script check must not.
    flags = agent.check(
        source_text="قال الشيخُ إنَّ الرّومَ أهلُ كتاب.",
        target_text="قال الشيخ إنَّ الرّوم أهل كتاب.",
        source_lang="ar",
        target_lang="el",
    )
    assert any(f.severity == "error" and "source script" in f.message for f in flags)


def test_consistency_agent_accepts_same_script_pairs():
    # en -> sv share the Latin script; a Latin target is not evidence of an
    # untranslated segment, or every correctly translated pair would flag.
    agent = ConsistencyAgent()
    flags = agent.check(
        source_text="The sun will not set.",
        target_text="Solen kommer inte att gå ner.",
        source_lang="en",
        target_lang="sv",
    )
    assert not any(f.severity == "error" for f in flags)


def test_consistency_agent_does_not_flag_identical_numbers():
    agent = ConsistencyAgent()
    flags = agent.check("42", "42", source_lang="en", target_lang="sv")
    assert not any(f.severity == "error" for f in flags)


def test_consistency_agent_accepts_a_real_translation():
    agent = ConsistencyAgent()
    flags = agent.check(
        source_text="Ὁ ἥλιος δὲν θὰ δύσει.",
        target_text="The sun will not set.",
        source_lang="el",
        target_lang="en",
    )
    assert not any(f.severity == "error" for f in flags)


def test_qa_agents_attribute_judge_spend():
    """D1 regression: QA ran two LLM judges per segment but nothing recorded
    the spend; reported cost understated a 10,581-segment book by ~21,000
    calls."""
    agent = HallucinationAgent(
        client=_StubClient("NO. Nothing added.", cost_usd=0.000123),
    )
    agent.check("Ήρθε.", "He came.", "el", "en")
    assert agent.last_cost_milli_cents == 12  # round(0.000123 * 100_000)

    fluent = FluencyAgent(
        client=_StubClient("GOOD. Reads naturally.", cost_usd=0.000234),
    )
    fluent.check("Καλημέρα.", "Good morning.", "el", "en")
    assert fluent.last_cost_milli_cents == 23


def test_qa_pipeline_returns_flags_and_accumulated_cost():
    """QAPipeline.run returns (flags, cost_milli_cents); deterministic agents
    contribute zero, LLM-backed agents contribute their last judge call."""
    from services.worker.agents.pipeline import QAPipeline

    fluency = FluencyAgent(
        client=_StubClient("GOOD. Reads naturally.", cost_usd=0.0001)
    )
    hallucination = HallucinationAgent(
        client=_StubClient("NO. Nothing added.", cost_usd=0.0002)
    )
    pipeline = QAPipeline(agents=[fluency, hallucination])

    flags, cost = pipeline.run(
        source_text="Ήρθε.",
        target_text="He came.",
        source_lang="el",
        target_lang="en",
    )
    assert flags == []
    assert cost == 30  # 10 + 20 milli-cents


def test_qa_pipeline_cost_survives_agent_failure():
    from services.worker.agents.pipeline import QAPipeline

    class _Boom(QAAgent):
        name = "boom"

        def check(self, *args, **kwargs):
            raise RuntimeError("judge down")

    pipeline = QAPipeline(agents=[_Boom()])
    flags, cost = pipeline.run("a", "b", "el", "en")
    assert any(f.severity == "info" for f in flags)
    assert cost == 0


def test_qa_agents_do_not_leave_stale_cost_on_empty_target():
    """A judge call that never happens must not bill the previous segment's
    cost: the agent instance is shared across worker threads, and the
    empty-target path returns without calling the judge."""
    agent = HallucinationAgent(
        client=_StubClient("NO. Nothing added.", cost_usd=0.0005),
    )
    agent.check("Ήρθε.", "He came.", "el", "en")
    assert agent.last_cost_milli_cents == 50

    # Empty target: no judge call, so the cost must reset to zero.
    agent.check("", "", "el", "en")
    assert agent.last_cost_milli_cents == 0

    fluent = FluencyAgent(
        client=_StubClient("GOOD. Reads naturally.", cost_usd=0.0005),
    )
    fluent.check("Καλημέρα.", "Good morning.", "el", "en")
    assert fluent.last_cost_milli_cents == 50
    fluent.check("Καλημέρα.", "", "el", "en")
    assert fluent.last_cost_milli_cents == 0
