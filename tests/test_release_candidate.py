"""Release readiness gate tests; no external services required."""
import unittest

from scripts.check_release_readiness import MINIMUM_ITEMS, check_readiness


def fixture():
    return "\n".join(
        f"## Phase {phase} — acceptance\n" + "\n".join("- [x] verified" for _ in range(count))
        for phase, count in MINIMUM_ITEMS.items()
    )


class ReleaseCandidateTests(unittest.TestCase):
    def test_completed_prerequisites(self):
        self.assertTrue(check_readiness(fixture() + "\n## Phase 7 — release\n- [ ] publication"))

    def test_unfinished_phase(self):
        with self.assertRaisesRegex(ValueError, "phase 2"):
            check_readiness(fixture().replace("## Phase 2 — acceptance\n- [x]", "## Phase 2 — acceptance\n- [ ]"))

    def test_missing_or_shortened_phase(self):
        for data in (fixture().split("## Phase 6")[0], fixture().replace("- [x] verified\n", "", 1)):
            with self.assertRaises(ValueError):
                check_readiness(data)

    def test_duplicate_phase(self):
        with self.assertRaisesRegex(ValueError, "duplicate phase"):
            check_readiness(fixture() + "\n## Phase 2 — duplicate\n- [x] verified")


if __name__ == "__main__":
    unittest.main()
