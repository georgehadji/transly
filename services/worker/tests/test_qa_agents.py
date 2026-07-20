"""Tests for QA agents."""

from services.worker.agents.consistency import ConsistencyAgent
from services.worker.agents.terminology import TerminologyAgent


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


def test_consistency_agent_detects_length_mismatch():
    agent = ConsistencyAgent()
    flags = agent.check(
        source_text="One two three four five six seven eight.",
        target_text="1",
        source_lang="en",
        target_lang="el",
    )
    assert any("ratio" in f.message for f in flags)
