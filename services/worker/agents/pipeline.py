"""QA pipeline that runs all agents on a segment."""

from services.worker.agents.base import QAAgent, QAFlag
from services.worker.agents.combined_judge import CombinedJudgeAgent
from services.worker.agents.consistency import ConsistencyAgent
from services.worker.agents.terminology import TerminologyAgent


class QAPipeline:
    def __init__(self, agents: list[QAAgent] | None = None):
        # CombinedJudgeAgent replaces FluencyAgent + HallucinationAgent in the
        # default set: they asked the same model about the same two texts, one
        # after the other. One call instead of two, and the segment crosses the
        # wire once instead of twice. The flags it emits keep the original
        # "fluency" and "hallucination" agent names, so stored qa_flags and the
        # dashboard are unaffected. Both original agents still exist and can be
        # passed in explicitly; the eval harness scores them individually.
        self.agents = agents or [
            TerminologyAgent(),
            ConsistencyAgent(),
            CombinedJudgeAgent(),
        ]

    def run(
        self,
        source_text: str,
        target_text: str,
        source_lang: str,
        target_lang: str,
        glossary: list[dict] | None = None,
    ) -> tuple[list[QAFlag], int]:
        """Run every agent, returning (flags, cost_milli_cents).

        D1: cost is the judge spend accumulated from the LLM-backed agents
        (fluency, hallucination), kept separate from translation `Segment.cost`
        so "what did translation cost" stays answerable. Deterministic agents
        report zero.
        """
        flags = []
        cost_milli_cents = 0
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
            cost_milli_cents += int(getattr(agent, "last_cost_milli_cents", 0))
        return flags, cost_milli_cents
