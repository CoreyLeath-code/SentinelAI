import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from scripts.check_release_readiness import MINIMUM_ITEMS
from scripts.review_final_acceptance import review

SHA = "a" * 40
OLDER = "b" * 40
TAG = "v0.2.0"
REPO = "owner/repo"
HASHES = {"main.tf": "c" * 64}


def roadmap():
    return "\n".join(
        f"## Phase {phase} — acceptance\n" + "\n".join("- [x] verified" for _ in range(count))
        for phase, count in MINIMUM_ITEMS.items()
    )


def git_fixture(_, *args):
    responses = {
        ("rev-parse", "HEAD"): SHA,
        ("status", "--porcelain"): "",
        ("tag", "--list", TAG): "",
        ("show", SHA + ":PRODUCTION_ROADMAP.md"): roadmap(),
        ("show", SHA + ":RELEASE_NOTES_" + TAG + ".md"): "candidate notes",
        ("show", SHA + ":CHANGELOG.md"): "## [0.2.0]",
        ("merge-base", "--is-ancestor", OLDER, SHA): "",
    }
    return responses[args]


class FinalAcceptanceTests(unittest.TestCase):
    @patch("scripts.review_final_acceptance.git", side_effect=git_fixture)
    def test_missing_live_evidence_and_failed_workflow_block(self, _):
        result = review(Path("."), REPO, SHA, TAG, None, Mock(side_effect=ValueError("failed CI")))
        self.assertEqual(len(result["automated_blockers"]), 2)
        self.assertFalse(result["release_authorized"])

    @patch("scripts.review_final_acceptance.git", side_effect=git_fixture)
    @patch("scripts.review_final_acceptance.verify_delivery", return_value=True)
    @patch("scripts.review_final_acceptance.terraform_hashes", return_value=HASHES)
    def test_consistent_evidence_never_authorizes_release(self, hashes, verify, git_call):
        with tempfile.TemporaryDirectory() as directory:
            evidence = Path(directory) / "delivery.json"
            evidence.write_text(json.dumps({"source_commit": OLDER}))
            result = review(Path("."), REPO, SHA, TAG, evidence, Mock())
            self.assertEqual(result["automated_blockers"], [])
            self.assertFalse(result["release_authorized"])
            self.assertEqual(len(result["manual_review_required"]), 4)
            verify.assert_called_once()
            git_call.assert_any_call(Path("."), "merge-base", "--is-ancestor", OLDER, SHA)
            hashes.side_effect = [HASHES, {"main.tf": "d" * 64}]
            result = review(Path("."), REPO, SHA, TAG, evidence, Mock())
            self.assertIn("live delivery evidence rejected: ValueError", result["automated_blockers"])

    @patch("scripts.review_final_acceptance.git")
    def test_reference_scope_requires_committed_decision(self, git_call):
        def scoped_git(root, *args):
            result = git_fixture(root, *args)
            if args == ("show", SHA + ":PRODUCTION_ROADMAP.md"):
                return "Maintainer scope decision for v0.2.0: reference release only\n" + result
            return result

        git_call.side_effect = scoped_git
        result = review(Path("."), REPO, SHA, TAG, None, Mock(), reference_only=True)
        self.assertEqual(result["automated_blockers"], [])
        self.assertEqual(result["scope"], "reference-only")
        self.assertFalse(result["release_authorized"])
        self.assertTrue(result["deferred_acceptance"])
        strict = review(Path("."), REPO, SHA, TAG, None, Mock())
        self.assertIn("approved live Firehose/S3 delivery and cleanup evidence missing", strict["automated_blockers"])
        failed = review(Path("."), REPO, SHA, TAG, None, Mock(side_effect=ValueError("failed CI")),
                        reference_only=True)
        self.assertTrue(failed["automated_blockers"])
        git_call.side_effect = git_fixture
        unapproved = review(Path("."), REPO, SHA, TAG, None, Mock(), reference_only=True)
        self.assertIn("reference-only scope not authorized by committed roadmap for this tag",
                      unapproved["automated_blockers"])

    def test_invalid_source_and_tag(self):
        for commit, tag in (("main", TAG), (SHA, "latest")):
            with self.subTest(commit=commit, tag=tag), self.assertRaises(ValueError):
                review(Path("."), REPO, commit, tag, None, Mock())

    @patch("scripts.review_final_acceptance.git")
    def test_dirty_checkout_and_existing_tag(self, git_call):
        overrides = {("status", "--porcelain"): " M README.md", ("tag", "--list", TAG): TAG}
        git_call.side_effect = lambda root, *args: overrides[args] if args in overrides else git_fixture(root, *args)
        result = review(Path("."), REPO, SHA, TAG, None, Mock())
        self.assertIn("checkout is not clean", result["automated_blockers"])
        self.assertIn("release tag already exists locally", result["automated_blockers"])


if __name__ == "__main__":
    unittest.main()
