"""Contract tests for Go coverage profile parsing."""
import unittest

from check_go_coverage import INTEGRATION_FLOORS, integration_gate, summarize


class GoCoverageTests(unittest.TestCase):
    def test_weighted_statement_coverage(self):
        result = summarize("mode: atomic\nsentinel/ingestion-service/auth.go:1.1,2.1 8 2\n"
                           "sentinel/ingestion-service/auth.go:3.1,4.1 2 0\n"
                           "sentinel/ingestion-service/main.go:1.1,2.1 10 0\n")
        self.assertEqual(result["statement_coverage_percent"], 40)
        self.assertTrue(result["authentication_gate_passed"])

    def test_below_threshold(self):
        result = summarize("mode: set\nsentinel/ingestion-service/auth.go:1.1,2.1 1 0\n")
        self.assertFalse(result["authentication_gate_passed"])

    def test_missing_and_duplicate_blocks(self):
        block = "sentinel/ingestion-service/auth.go:1.1,2.1 1 1\n"
        for invalid in ("mode: atomic\n", "mode: atomic\n" + block + block,
                        "mode: atomic\nother/auth.go:1.1,2.1 1 1\n"):
            with self.assertRaises(ValueError):
                summarize(invalid)

    def test_integration_regression_floors(self):
        result = {"statement_coverage_percent": 80, "files": {
            "sentinel/ingestion-service/" + name: {"statement_coverage_percent": floor}
            for name, floor in INTEGRATION_FLOORS.items()
        }}
        self.assertEqual(integration_gate(result), [])
        result["statement_coverage_percent"] = 79.99
        result["files"].pop("sentinel/ingestion-service/outbox_worker.go")
        self.assertEqual(len(integration_gate(result)), 2)


if __name__ == "__main__":
    unittest.main()
