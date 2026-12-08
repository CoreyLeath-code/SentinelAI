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
                fixed = item.get("FixedVersion") or "unavailable"
                if not isinstance(fixed, str):
                    raise ValueError("invalid fixed version")
                issues.add((severity, item["VulnerabilityID"], item["PkgName"],
                            item["InstalledVersion"], fixed))
    return sorted(issues)


def locations(report):
    """Preserve scanner-reported package locations without changing deduplication."""
    findings(report)
    evidence = []
    for result in report["Results"]:
        for item in result.get("Vulnerabilities") or []:
            if item["Severity"] not in {"HIGH", "CRITICAL"}:
                continue
            layer = item.get("Layer") or {}
            evidence.append({
                "id": item["VulnerabilityID"],
                "package": item["PkgName"],
                "installed": item["InstalledVersion"],
                "target": result["Target"],
                "type": result.get("Type"),
                "package_path": item.get("PkgPath"),
                "package_id": item.get("PkgID"),
                "layer_digest": layer.get("Digest") if isinstance(layer, dict) else None,
                "layer_diff_id": layer.get("DiffID") if isinstance(layer, dict) else None,
            })
    return evidence


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("report", type=Path)
    parser.add_argument("--enforce", action="store_true")
    args = parser.parse_args()
    try:
        report = json.loads(args.report.read_text(encoding="utf-8"))
        issues = findings(report)
        evidence = locations(report)
    except (OSError, ValueError, TypeError) as exc:
        parser.exit(2, "Invalid scan evidence: " + str(exc) + "\n")
    counts = {severity: sum(row[0] == severity for row in issues)
              for severity in ("HIGH", "CRITICAL")}
    print(json.dumps({"counts": counts, "enforced": args.enforce}))
    for severity, identifier, package, installed, fixed in issues:
        print(json.dumps({"severity": severity, "id": identifier, "package": package,
                          "installed": installed, "fixed": fixed}, ensure_ascii=True))
    for entry in evidence:
        print(json.dumps({"location": entry}, ensure_ascii=True))
    return int(args.enforce and bool(issues))


if __name__ == "__main__":
    raise SystemExit(main())
