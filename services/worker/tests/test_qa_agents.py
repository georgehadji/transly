"""Tests for QA agents."""

from dataclasses import dataclass

from services.worker.agents.base import verdict
from services.worker.agents.consistency import ConsistencyAgent
from services.worker.agents.fluency import FluencyAgent
from services.worker.agents.hallucination import HallucinationAgent
from services.worker.agents.terminology import TerminologyAgent


@dataclass
class _Reply:
    text: str


class _StubClient:
    """Stands in for OpenRouterClient, returning a canned judge reply."""

    def __init__(self, text: str):
        self._text = text

    def translate(self, model, system_prompt, user_prompt):
        return _Reply(self._text)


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
