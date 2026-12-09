"""Calibration protocol unit tests."""
import unittest

from calibrate_drift import CALIBRATION_SEEDS, EVALUATION_SEEDS, fit, paired_metrics, upper_quantile
from evaluate_drift_quality import SEEDS


class CalibrationTests(unittest.TestCase):
    def test_order_statistic(self):
        self.assertEqual(upper_quantile(list(range(100)), .025), 98)
        for sample in ([], [1], [float("nan")] * 100, [-1] * 100):
            with self.assertRaises(ValueError):
                upper_quantile(sample, .025)

    def test_separate_seeds(self):
        seeds = SEEDS + CALIBRATION_SEEDS + EVALUATION_SEEDS
        self.assertEqual(len(set(seeds)), len(seeds))

    def test_deterministic_fit(self):
        small = fit(128)
        large = fit(1024)
        self.assertEqual(small, fit(128))
        self.assertEqual(small["null_pairs"], 400)
        self.assertGreater(small["psi"], large["psi"])
        self.assertGreater(small["ks"], large["ks"])

    def test_paired_comparison(self):
        result = paired_metrics([
            {"label": False, "fixed": True, "calibrated": False},
            {"label": True, "fixed": True, "calibrated": True},
        ])
        self.assertEqual(result["fixed"]["fp"], 1)
        self.assertEqual(result["calibrated"]["fp"], 0)
        self.assertEqual(result["calibrated"]["tp"], 1)


if __name__ == "__main__":
    unittest.main()
