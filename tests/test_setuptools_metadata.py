"""Regression tests for read-only Python package attribution."""
import tempfile
import unittest
import zipfile
from pathlib import Path

from scripts.inspect_setuptools_metadata import inspect

METADATA = b"Metadata-Version: 2.1\nName: setuptools\nVersion: 70.3.0\n"


class PackageAttributionTests(unittest.TestCase):
    def test_installed_and_archived_metadata(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "METADATA").write_bytes(METADATA)
            with zipfile.ZipFile(root / "bundled.whl", "w") as archive:
                archive.writestr("setuptools-70.3.0.dist-info/METADATA", METADATA)
                archive.writestr("other.dist-info/METADATA", b"Name: other\nVersion: 1\n")
                archive.writestr("../outside", b"not extracted")
            result = inspect(root)
            self.assertEqual(len(result["entries"]), 2)
            self.assertEqual({entry["origin"] for entry in result["entries"]}, {"filesystem", "archive"})
            self.assertEqual({entry["version"] for entry in result["entries"]}, {"70.3.0"})
            self.assertFalse(result["read_errors"])
            self.assertTrue(result["diagnostic_only"])

    def test_missing_metadata_and_symlink(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "ordinary.txt").write_bytes(METADATA)
            (root / "METADATA").symlink_to(root / "ordinary.txt")
            self.assertEqual(inspect(root)["entries"], [])

    def test_unrelated_distribution(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "METADATA").write_bytes(b"Name: pip\nVersion: 26.3\n")
            self.assertEqual(inspect(root)["entries"], [])


if __name__ == "__main__":
    unittest.main()
