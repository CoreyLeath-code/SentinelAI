import pytest

from scripts.assess_os_packages import candidates, parse_inventory


def report(*packages):
    return {
        "SchemaVersion": 2,
        "Results": [{
            "Target": "debian",
            "Vulnerabilities": [
                {"Severity": "HIGH", "VulnerabilityID": "CVE-TEST",
                 "PkgName": name, "InstalledVersion": version}
                for name, version in packages
            ],
        }],
    }


def test_classifies_protected_and_optional_packages():
    inventory = parse_inventory(
        "mount\t1\tyes\t\trequired\tinstalled\n"
        "libfoo:amd64\t2\tno\tno\toptional\tinstalled\n"
        "other\t3\tno\tyes\toptional\tinstalled\n"
        "removed\t1\tno\tno\toptional\tconfig-files\n"
    )
    rows = {row["package"]: row for row in candidates(
        report(("mount", "1"), ("libfoo", "2"), ("other", "3"), ("removed", "1")), inventory)}
    assert rows["mount"]["status"] == rows["other"]["status"] == "protected"
    assert rows["libfoo"]["status"] == "simulation_only"
    assert rows["libfoo"]["binary"] == "libfoo:amd64"
    assert rows["removed"]["status"] == "unmatched_or_ambiguous"


def test_exact_version_and_architecture_ambiguity():
    inventory = parse_inventory(
        "libfoo:amd64\t2\tno\tno\toptional\tinstalled\n"
        "libfoo:arm64\t2\tno\tno\toptional\tinstalled\n"
    )
    assert all(row["status"] == "unmatched_or_ambiguous" for row in
               candidates(report(("libfoo", "2"), ("libfoo", "3")), inventory))


def test_invalid_inventory_rejected():
    with pytest.raises(ValueError):
        parse_inventory("--bad\t1\tno\tno\toptional\tinstalled\n")


def test_advisory_and_fix_attribution():
    payload = report(("libfoo", "2"))
    item = payload["Results"][0]["Vulnerabilities"][0]
    payload["Results"][0]["Vulnerabilities"].append(
        dict(item, VulnerabilityID="CVE-OTHER", FixedVersion="3")
    )
    inventory = parse_inventory("libfoo\t2\tno\tno\toptional\tinstalled\n")
    row = candidates(payload, inventory)[0]
    assert row["advisories"] == ["CVE-OTHER", "CVE-TEST"]
    assert row["reported_fixed_versions"] == ["3"]
    assert row["unfixed_findings"] == 1
