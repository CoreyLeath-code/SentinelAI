"""Offline tests for the versioned performance gate."""
import copy
import json
import unittest

from check_performance import BASELINE, check


class PerformanceGateTests(unittest.TestCase):
    def setUp(self):
        self.baseline = json.loads(BASELINE.read_text())
        self.result = {
            "schema_version": 1, "contract_version": 2, "seed": 20261208,
            "commit_sha": "fixture",
            "environment": {"platform": "Linux-fixture-x86_64", "logical_cpus": 4,
                            "python": "3.11.18"},
            "scenarios": [
                {"bins": row["bins"], "concurrency": row["concurrency"],
                 "attempts": 200, "successes": 200, "errors": 0,
                 "throughput_successes_s": row["ops"], "latency_ms": {"p95": row["p95"]}}
                for row in self.baseline["native"]
            ],
        }

    def test_native_reference_passes(self):
        self.assertEqual(check("native", self.result, self.baseline), [])

    def test_native_regressions_fail(self):
        for key, value in (("throughput_successes_s", 1), ("errors", 1)):
            result = copy.deepcopy(self.result)
            result["scenarios"][0][key] = value
            self.assertTrue(check("native", result, self.baseline))
        self.result["scenarios"][0]["latency_ms"]["p95"] = float("nan")
        self.assertTrue(check("native", self.result, self.baseline))

    def test_missing_scenario_or_incompatible_runner(self):
        self.result["scenarios"].pop()
        self.assertTrue(check("native", self.result, self.baseline))
        self.result["environment"]["logical_cpus"] = 2
        self.assertIn("runner profile differs; review and version a new baseline",
                      check("native", self.result, self.baseline))

    def test_soak_accounting_and_monitoring(self):
        result = {
            "schema_version": 1, "commit_sha": "fixture",
            "environment": self.result["environment"], "mode": "short",
            "duration_target_seconds": 15, "scheduled_rate_rps": 40,
            "scheduled": 600, "status_counts": {"202": 600}, "missed_arrivals": 0,
            "elapsed_seconds_including_drain": 15.001, "accepted_unique": 600,
            "persisted_rows": 600, "container_restarts_unchanged": True,
            "monitor_errors": [], "resources": [{}] * 5, "resource_sample_count": 3,
            "max_sample_gap_seconds": 5, "accepted_per_second": 39.99,
            "accepted_latency_ms": {"p95": 2.32}, "failure_fraction": 0,
            "failures": [], "missing_accepted": 0, "unexpected_rows": 0,
            "duplicate_rows": 0,
        }
        self.assertEqual(check("soak", result, self.baseline), [])
        for key, value in (("duplicate_rows", 1), ("max_sample_gap_seconds", 20),
                           ("container_restarts_unchanged", False), ("missed_arrivals", 1)):
            changed = dict(result, **{key: value})
            self.assertTrue(check("soak", changed, self.baseline))


if __name__ == "__main__":
    unittest.main()
