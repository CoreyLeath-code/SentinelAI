"""Offline regression contracts for the workflow reference gate."""
import unittest

from check_action_pins import check_workflow, immutable


class ActionPinTests(unittest.TestCase):
    def test_immutable_references(self):
        for ref in (
            "actions/checkout@" + "a" * 40,
            "owner/repo/.github/workflows/test.yml@" + "1" * 40,
            "./.github/workflows/local.yml",
            "docker://alpine@sha256:" + "a" * 64,
        ):
            with self.subTest(ref=ref):
                self.assertTrue(immutable(ref))

    def test_mutable_references(self):
        for ref in ("actions/checkout@v4", "owner/repo@main",
                    "owner/repo@1234567", "docker://alpine:latest",
                    "owner/repo@" + "g" * 40, None):
            with self.subTest(ref=ref):
                self.assertFalse(immutable(ref))

    def test_job_and_step_refs_including_quoted_yaml(self):
        source = """
jobs:
  reuse:
    uses: 'owner/repo/.github/workflows/build.yml@main'
  build:
    runs-on: ubuntu-latest
    steps:
      - {uses: "actions/checkout@v4"}
      - run: |
          echo "uses: not-an-action"
      - uses: ./local
"""
        issues = check_workflow(source)
        self.assertEqual(len(issues), 2)
        self.assertIn("reuse", issues[0])
        self.assertIn("build step 1", issues[1])

    def test_valid_workflow(self):
        self.assertEqual(check_workflow(
            "jobs:\n  build:\n    steps:\n      - uses: actions/checkout@" + "a" * 40
        ), [])

    def test_missing_jobs(self):
        self.assertEqual(check_workflow("name: empty"), ["missing jobs mapping"])


if __name__ == "__main__":
    unittest.main()
