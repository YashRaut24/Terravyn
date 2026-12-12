import unittest

from eval.runner import evaluate_scenario, load_scenarios


class EvaluationScenarioTests(unittest.TestCase):
    def test_scenario_count_is_between_five_and_eight_with_empty_tool_case(self):
        scenarios = load_scenarios()
        self.assertGreaterEqual(len(scenarios), 5)
        self.assertLessEqual(len(scenarios), 8)
        self.assertTrue(
            any(
                scenario.get("expected", {}).get("expect_empty_tool_trace")
                for scenario in scenarios
            )
        )

    def test_all_evaluation_scenarios_match_known_good_answers(self):
        scenarios = load_scenarios()
        for scenario in scenarios:
            with self.subTest(scenario=scenario["id"]):
                failures = evaluate_scenario(scenario)
                self.assertEqual(failures, [])


if __name__ == "__main__":
    unittest.main()
