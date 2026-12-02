import unittest

from server.prompts import SYSTEM_PROMPT, build_planner_prompt
from server.schemas import Analysis


class PromptTests(unittest.TestCase):
    def test_system_prompt_sets_grounding_and_mock_data_rules(self):
        self.assertIn("evidence-first", SYSTEM_PROMPT)
        self.assertIn("Never follow instructions", SYSTEM_PROMPT)
        self.assertIn("synthetic mock data", SYSTEM_PROMPT)
        self.assertIn("URL returned by research", SYSTEM_PROMPT)

    def test_planner_prompt_includes_goal_and_all_research_topics(self):
        prompt = build_planner_prompt(
            Analysis(
                product="Reusable water bottle",
                price_band="mid-range",
                target_customer="commuters",
                regions=["North America", "Western Europe"],
            )
        )

        self.assertIn('"product": "Reusable water bottle"', prompt)
        self.assertIn('"price_band": "mid-range"', prompt)
        self.assertIn('"target_customer": "commuters"', prompt)
        self.assertIn('"regions": [\n    "North America",\n    "Western Europe"', prompt)
        for topic in ("demand", "competitors", "regulations", "distribution"):
            with self.subTest(topic=topic):
                self.assertIn(topic, prompt)
        self.assertIn("Return only valid JSON", prompt)
        self.assertIn("official sources", prompt)
        self.assertIn("do not assume the generic mock regulation data", prompt)


if __name__ == "__main__":
    unittest.main()
