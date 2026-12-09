"""Tests for source-only gcov line coverage accounting."""
import unittest
from pathlib import Path

from check_native_coverage import summarize


class NativeCoverageTests(unittest.TestCase):
    def test_exact_source_and_duplicate_line_entries(self):
        source = Path("drift-engine/drift_engine.cpp").resolve()
        report = {"files": [
            {"file": str(source), "lines": [
                {"line_number": 1, "count": 0},
                {"line_number": 1, "count": 1},
                {"line_number": 2, "count": 0},
            ]},
            {"file": "/usr/include/example.h", "lines": [
                {"line_number": 1, "count": 100},
            ]},
        ]}
        result = summarize(report, source)
        self.assertEqual(result["executable_lines"], 2)
        self.assertEqual(result["covered_lines"], 1)
        self.assertEqual(result["uncovered_lines"], [2])
        self.assertEqual(result["line_coverage_percent"], 50)

    def test_missing_or_empty_source_rejected(self):
        source = Path("drift-engine/drift_engine.cpp").resolve()
        for report in ({"files": []}, {"files": [{"file": str(source), "lines": []}]}):
            with self.assertRaises(ValueError):
                summarize(report, source)


if __name__ == "__main__":
    unittest.main()
