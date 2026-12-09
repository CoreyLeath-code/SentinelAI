#!/usr/bin/env python3
"""Read-only Debian package removal assessment; never a vulnerability waiver."""
import argparse
import json
import re
import subprocess
from pathlib import Path

from scripts.check_image_vulnerabilities import findings

PACKAGE = re.compile(r"[a-z0-9][a-z0-9+.-]+(?::[a-z0-9-]+)?", re.ASCII)
FORMAT = "${binary:Package}\t${Version}\t${Essential}\t${Protected}\t${Priority}\t${db:Status-Status}\n"


def parse_inventory(text):
    rows = {}
    for line in text.splitlines():
        name, version, essential, protected, priority, status = line.split("\t")
        if status != "installed":
            continue
        if not PACKAGE.fullmatch(name) or name in rows:
            raise ValueError("invalid or duplicate installed Debian package")
        rows[name] = {
            "version": version, "essential": essential == "yes",
            "protected": protected == "yes", "priority": priority,
        }
    return rows


def candidates(report, inventory):
    result = []
    issues = findings(report)
    for package, version in sorted({(row[2], row[3]) for row in issues}):
        advisories = [row for row in issues if (row[2], row[3]) == (package, version)]
        detail = {
            "advisories": sorted({row[1] for row in advisories}),
            "reported_fixed_versions": sorted({row[4] for row in advisories if row[4] != "unavailable"}),
            "unfixed_findings": sum(row[4] == "unavailable" for row in advisories),
        }
        matches = [
            name for name, info in inventory.items()
            if (name == package or name.split(":")[0] == package) and info["version"] == version
        ]
        if len(matches) != 1:
            result.append({"package": package, "version": version,
                           "status": "unmatched_or_ambiguous", **detail})
            continue
        name = matches[0]
        info = inventory[name]
        blocked = any((
            info["essential"], info["protected"],
            info["priority"] in {"required", "important"},
        ))
        result.append({"package": package, "version": version, "binary": name,
                       **info, **detail, "status": "protected" if blocked else "simulation_only"})
    return result


def run(image, *args):
    return subprocess.run(
        ["docker", "run", "--rm", "--pull=never", "--network", "none", "--read-only",
         "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
         "--user", "0:0", "--env", "LC_ALL=C", "--entrypoint", args[0],
         image, *args[1:]],
        capture_output=True, text=True, timeout=60, check=False,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("image")
    parser.add_argument("report", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    # Only local fixed tags supplied by the workflow; scanner data never controls image selection.
    if not re.fullmatch(r"[a-z0-9][a-z0-9._/-]*:[a-z0-9][a-z0-9._-]*", args.image):
        parser.error("expected a local image tag")
    inventory_result = run(args.image, "dpkg-query", "-W", "-f=" + FORMAT)
    inventory_result.check_returncode()
    inventory = parse_inventory(inventory_result.stdout)
    if not inventory:
        raise ValueError("empty installed Debian inventory")
    report = json.loads(args.report.read_text())
    assessment = candidates(report, inventory)
    for item in assessment:
        if item["status"] != "simulation_only":
            continue
        # apt simulation only, no network, no writable root, no actual removals.
        simulation = run(args.image, "apt-get", "-s", "-o", "Debug::NoLocking=true",
                         "remove", item["binary"])
        item["returncode"] = simulation.returncode
        item["stdout"] = simulation.stdout
        item["stderr"] = simulation.stderr
        item["planned_removals"] = [
            line.split()[1] for line in simulation.stdout.splitlines()
            if line.startswith("Remv ") and len(line.split()) >= 2
        ]
    payload = {
        "diagnostic_only": True,
        "findings_with_reported_fix": sum(row[4] != "unavailable" for row in findings(report)),
        "findings_without_reported_fix": sum(row[4] == "unavailable" for row in findings(report)),
        "installed_packages": inventory,
        "assessment": assessment,
    }
    args.output.write_text(json.dumps(payload, indent=2) + "\n")
    print(json.dumps({"packages_assessed": len(assessment),
                      "simulations": sum("returncode" in row for row in assessment),
                      "protected": sum(row["status"] == "protected" for row in assessment)}))


if __name__ == "__main__":
    main()
