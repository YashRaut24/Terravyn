import unittest

from backend.services.agent import has_enough_evidence, update_open_gaps
from backend.models.schemas import AgentState, Finding


class AgentStopRuleTests(unittest.TestCase):
    def test_enough_evidence_requires_all_topics_without_open_gaps(self):
        state = AgentState(region="North America")
        required_topics = {
            "demand",
            "competitors",
            "regulations",
            "distribution",
        }

        for topic in required_topics:
            state.findings.append(
                Finding(
                    region="North America",
                    topic=topic,
                    claim=f"{topic} finding",
                    evidence="Supporting tool evidence",
                    source_url=None,
                    confidence="medium",
                )
            )

        self.assertTrue(has_enough_evidence(state, required_topics))

        update_open_gaps(state, ["Official regulation source not found"])
        self.assertFalse(has_enough_evidence(state, required_topics))

    def test_open_gaps_are_deduplicated_and_resolved_gaps_are_removed(self):
        state = AgentState(region="North America")
        unresolved = "Evidence missing or unresolved for demand"

        update_open_gaps(state, [unresolved, unresolved])
        self.assertEqual(state.open_gaps, [unresolved])

        update_open_gaps(state, ["A second gap"], resolved_gaps={unresolved})
        self.assertEqual(state.open_gaps, ["A second gap"])


if __name__ == "__main__":
    unittest.main()
