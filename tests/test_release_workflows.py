"""Offline contracts for exact-source release workflow selection."""
import copy
import unittest

from scripts.check_release_workflows import REQUIRED, check_all, select_success

REPO = "owner/repo"
SHA = "a" * 40


def run(**changes):
    item = {"id": 101, "run_number": 5, "run_attempt": 1, "head_sha": SHA,
            "head_branch": "main", "head_repository": {"full_name": REPO},
            "event": "push", "status": "completed", "conclusion": "success"}
    item.update(changes)
    return item


def report(*runs):
    return {"total_count": len(runs), "workflow_runs": list(runs)}


class ReleaseWorkflowTests(unittest.TestCase):
    def test_complete_evidence(self):
        result = check_all(REPO, SHA, lambda *_: report(run()))
        self.assertEqual(set(result["workflows"]), set(REQUIRED))
        self.assertEqual(result["source_commit"], SHA)

    def test_missing_workflow_blocks(self):
        with self.assertRaisesRegex(ValueError, "release blocked by ci.yml"):
            check_all(REPO, SHA, lambda *_: report())

    def test_multiple_failed_workflows_reported(self):
        with self.assertRaises(ValueError) as caught:
            check_all(REPO, SHA, lambda *_: report())
        for workflow in REQUIRED:
            self.assertIn(f"release blocked by {workflow}:", str(caught.exception))

    def test_newest_failure_or_pending_blocks_old_success(self):
        for state in ({"status": "queued", "conclusion": None},
                      {"status": "completed", "conclusion": "failure"},
                      {"status": "completed", "conclusion": "cancelled"},
                      {"status": "completed", "conclusion": "skipped"}):
            with self.subTest(state=state), self.assertRaises(ValueError):
                select_success(report(run(), run(id=102, run_number=6, **state)), SHA, REPO)

    def test_successful_rerun(self):
        result = select_success(report(run(conclusion="failure"),
                                       run(run_attempt=2)), SHA, REPO)
        self.assertEqual(result["run_attempt"], 2)

    def test_wrong_identity(self):
        for change in ({"head_sha": "b" * 40}, {"event": "pull_request"},
                       {"head_branch": "feature"}, {"head_repository": {"full_name": "other/repo"}}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                select_success(report(run(**change)), SHA, REPO)

    def test_invalid_or_truncated_inventory(self):
        for payload in ({}, {"total_count": 2, "workflow_runs": [run()]},
                        report(run(run_attempt=0)), report(run(id=True))):
            with self.subTest(payload=payload), self.assertRaises(ValueError):
                select_success(payload, SHA, REPO)


if __name__ == "__main__":
    unittest.main()
