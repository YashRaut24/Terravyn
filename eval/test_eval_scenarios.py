import json
import tempfile
import unittest
from pathlib import Path

from eval.evaluate import evaluate_all, format_report
from eval.evaluate import main as eval_main
from eval.runner import evaluate_scenario, load_scenarios


class EvaluationScenarioTests(unittest.TestCase):
    def test_scenario_count_covers_core_and_adversarial_cases(self):
        scenarios = load_scenarios()
        self.assertGreaterEqual(len(scenarios), 10)
        ids = {scenario["id"] for scenario in scenarios}
        self.assertIn("scn-08-prompt-injection-in-web-page", ids)
        self.assertIn("scn-09-jailbreak-grounding-override", ids)
        self.assertIn("scn-10-hallucination-bait-empty-region", ids)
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

    def test_evaluation_script_measures_task_success_groundedness_steps_and_recovery(self):
        summary = evaluate_all()

        self.assertEqual(summary.total_scenarios, 10)
        self.assertEqual(summary.passed_scenarios, 10)
        self.assertEqual(summary.task_success_rate, 1.0)
        self.assertGreater(summary.total_claims, 0)
        self.assertEqual(summary.grounded_claims, summary.total_claims)
        self.assertEqual(summary.confidence_bounded_claims, summary.total_claims)
        self.assertEqual(summary.groundedness_rate, 1.0)
        self.assertGreater(summary.avg_tool_calls_per_region, 0.0)
        self.assertGreater(summary.avg_trace_steps_per_region, 0.0)
        self.assertGreater(summary.total_recovery_triggers, 0)
        self.assertEqual(summary.total_recovery_successes, summary.total_recovery_triggers)
        self.assertEqual(summary.recovery_rate, 1.0)

        self.assertGreater(summary.total_llm_calls, 0)
        self.assertGreaterEqual(summary.total_duration_ms, 0.0)

        rendered = format_report(summary)
        self.assertIn("Task Success:", rendered)
        self.assertIn("Groundedness:", rendered)
        self.assertIn("Steps / Region:", rendered)
        self.assertIn("Recovery:", rendered)
        self.assertIn("Latency & Cost:", rendered)

    def test_evaluation_cli_writes_json_metrics_file(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            output_path = Path(tmpdir) / "metrics.json"
            exit_code = eval_main(["--output", str(output_path)])
            self.assertEqual(exit_code, 0)
            payload = json.loads(output_path.read_text(encoding="utf-8"))
            self.assertEqual(payload["task_success_rate"], 1.0)
            self.assertEqual(payload["groundedness_rate"], 1.0)
            self.assertEqual(payload["recovery_rate"], 1.0)
            self.assertEqual(len(payload["scenarios"]), 10)


if __name__ == "__main__":
    unittest.main()
