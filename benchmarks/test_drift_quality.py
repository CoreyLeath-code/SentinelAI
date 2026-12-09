"""Offline contracts for the synthetic evaluation protocol."""
import unittest

from evaluate_drift_quality import cases, metrics, wilson


class QualityProtocol(unittest.TestCase):
    def test_case_labels_and_reproducibility(self):
        first = list(cases())
        self.assertEqual(first, list(cases()))
        self.assertEqual(len(first), 600)
        self.assertEqual(len({row[:4] for row in first}), 600)
        for _, family, size, _, label, expected, actual in first:
            self.assertEqual(label, family != "stable")
            self.assertEqual(sum(expected), size)
            self.assertEqual(sum(actual), size)
            if family == "sparse_support":
                self.assertTrue(all(a * b == 0 for a, b in zip(expected, actual)))

    def test_confusion_and_undefined_metrics(self):
        rows = [{"label": a, "predicted": b} for a, b in
                [(True, True), (True, False), (False, True), (False, False)]]
        result = metrics(rows)
        for key in ("tp", "tn", "fp", "fn"):
            self.assertEqual(result[key], 1)
        for key in ("precision", "recall", "f1", "false_positive_rate", "false_negative_rate"):
            self.assertEqual(result[key], .5)
        self.assertIsNone(metrics([{"label": False, "predicted": False}])["recall"])

    def test_wilson_bounds(self):
        self.assertIsNone(wilson(0, 0))
        for hits in (0, 5, 10):
            lower, upper = wilson(hits, 10)
            self.assertLessEqual(0, lower)
            self.assertLessEqual(lower, hits / 10 + 1e-12)
            self.assertGreaterEqual(upper, hits / 10 - 1e-12)
            self.assertLessEqual(upper, 1)


if __name__ == "__main__":
    unittest.main()
