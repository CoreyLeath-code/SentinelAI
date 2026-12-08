#!/usr/bin/env python3
"""Fail closed on missing scan evidence or unresolved high/critical vulnerabilities."""
import argparse
import json
from pathlib import Path


def findings(report):
    if not isinstance(report, dict) or report.get("SchemaVersion") != 2:
        raise ValueError("unsupported or missing Trivy report schema")
    results = report.get("Results")
    if not isinstance(results, list) or not results:
        raise ValueError("missing image scan targets")
    issues = set()
    for result in results:
        if not isinstance(result, dict) or not result.get("Target"):
            raise ValueError("invalid scan target")
        vulnerabilities = result.get("Vulnerabilities")
        if vulnerabilities is None:
            vulnerabilities = []
        if not isinstance(vulnerabilities, list):
            raise ValueError("invalid vulnerability inventory")
        for item in vulnerabilities:
            if not isinstance(item, dict):
                raise ValueError("invalid vulnerability entry")
            severity = item.get("Severity")
            if severity not in {"UNKNOWN", "LOW", "MEDIUM", "HIGH", "CRITICAL"}:
                raise ValueError("invalid vulnerability severity")
            if severity in {"HIGH", "CRITICAL"}:
                required = ("VulnerabilityID", "PkgName", "InstalledVersion")
                if not all(isinstance(item.get(key), str) and item[key] for key in required):
                    raise ValueError("incomplete vulnerability entry")
                issues.add((severity, item["VulnerabilityID"], item["PkgName"],
                            item["InstalledVersion"], item.get("FixedVersion") or "unavailable"))
    return sorted(issues)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("report", type=Path)
    parser.add_argument("--enforce", action="store_true")
    args = parser.parse_args()
    try:
        issues = findings(json.loads(args.report.read_text(encoding="utf-8")))
    except (OSError, ValueError, TypeError) as exc:
        parser.exit(2, "Invalid scan evidence: " + str(exc) + "\n")
    counts = {severity: sum(row[0] == severity for row in issues)
              for severity in ("HIGH", "CRITICAL")}
    print(json.dumps({"counts": counts, "enforced": args.enforce}))
    for severity, identifier, package, installed, fixed in issues:
        print(json.dumps({"severity": severity, "id": identifier, "package": package,
                          "installed": installed, "fixed": fixed}, ensure_ascii=True))
    return int(args.enforce and bool(issues))


if __name__ == "__main__":
    raise SystemExit(main())
