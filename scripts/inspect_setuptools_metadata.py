#!/usr/bin/env python3
"""Read-only diagnostic attribution of scanner Python package findings in an exported rootfs."""
import argparse
import email
import hashlib
import json
import re
import zipfile
from pathlib import Path

MAX_METADATA = 2 * 1024 * 1024


def normalize(name):
    return re.sub(r"[-_.]+", "-", name).lower()


def metadata_entry(data, path, origin):
    if len(data) > MAX_METADATA:
        raise ValueError("oversized package metadata")
    msg = email.message_from_bytes(data)
    name, version = msg.get("Name"), msg.get("Version")
    if not name or not version or normalize(name) != "setuptools":
        return None
    return {"name": name, "version": version, "path": path,
            "origin": origin, "metadata_sha256": hashlib.sha256(data).hexdigest()}


def inspect(root):
    entries = []
    errors = []
    # Read metadata only, never extract archives or import untrusted packages.
    for path in root.rglob("*"):
        if path.is_symlink() or not path.is_file():
            continue
        relative = path.relative_to(root).as_posix()
        try:
            if path.name in ("METADATA", "PKG-INFO"):
                if path.stat().st_size > MAX_METADATA:
                    continue
                entry = metadata_entry(path.read_bytes(), relative, "filesystem")
                if entry:
                    entries.append(entry)
            elif path.suffix.lower() in (".whl", ".egg", ".zip"):
                if not zipfile.is_zipfile(path):
                    continue
                with zipfile.ZipFile(path) as archive:
                    for member in archive.infolist():
                        if member.filename.rsplit("/", 1)[-1] not in ("METADATA", "PKG-INFO"):
                            continue
                        if member.file_size > MAX_METADATA:
                            continue
                        entry = metadata_entry(archive.read(member), relative + "!" + member.filename, "archive")
                        if entry:
                            entries.append(entry)
        except (OSError, ValueError, RuntimeError, zipfile.BadZipFile) as exc:
            errors.append({"path": relative, "error": type(exc).__name__})
    return {"entries": sorted(entries, key=lambda entry: entry["path"]),
            "read_errors": errors, "diagnostic_only": True}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    if not args.root.is_dir():
        parser.exit(2, "missing exported filesystem\n")
    result = inspect(args.root)
    args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"metadata_matches": len(result["entries"]),
                      "read_errors": len(result["read_errors"])}))


if __name__ == "__main__":
    main()
