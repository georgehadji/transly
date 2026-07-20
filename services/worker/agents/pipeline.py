"""QA pipeline that runs all agents on a segment."""

from services.worker.agents.base import QAAgent, QAFlag
from services.worker.agents.consistency import ConsistencyAgent
from services.worker.agents.fluency import FluencyAgent
from services.worker.agents.hallucination import HallucinationAgent
from services.worker.agents.terminology import TerminologyAgent


class QAPipeline:
    def __init__(self, agents: list[QAAgent] | None = None):
        self.agents = agents or [
            TerminologyAgent(),
            ConsistencyAgent(),
            FluencyAgent(),
            HallucinationAgent(),
        ]

    def run(
        self,
        source_text: str,
        target_text: str,
        source_lang: str,
        target_lang: str,
        glossary: list[dict] | None = None,
    ) -> list[QAFlag]:
        flags = []
        for agent in self.agents:
            try:
                agent_flags = agent.check(
                    source_text,
                    target_text,
                    source_lang,
                    target_lang,
                    glossary,
                )
                flags.extend(agent_flags)
            except Exception as e:
                flags.append(
                    QAFlag(
                        agent=agent.name,
                        severity="info",
                        message=f"Agent failed: {e}",
                    )
                )
        return flags
