"""Read gcov JSON and enforce the native drift engine line-coverage floor."""
import argparse
import gzip
import json
from pathlib import Path
import subprocess


def summarize(report, source):
    matches = [entry for entry in report["files"]
               if Path(entry["file"]).resolve() == source.resolve()]
    if len(matches) != 1:
        raise ValueError("expected exactly one native source coverage record")
    lines = {}
    for row in matches[0]["lines"]:
        number, count = row["line_number"], row["count"]
        if type(number) is not int or number <= 0 or type(count) is not int or count < 0:
            raise ValueError("invalid line counter")
        lines[number] = max(lines.get(number, 0), count)
    if not lines:
        raise ValueError("missing executable source lines")
    uncovered = sorted(number for number, count in lines.items() if not count)
    total = len(lines)
    return {"executable_lines": total, "covered_lines": total - len(uncovered),
            "uncovered_lines": uncovered, "line_coverage_percent": 100 * (total - len(uncovered)) / total}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    with gzip.open(args.report, "rt", encoding="utf-8") as handle:
        result = summarize(json.load(handle), args.source)
    result["source"] = "drift-engine/drift_engine.cpp"
    result["commit_sha"] = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    result["minimum_line_coverage_percent"] = 80
    args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=2))
    if result["line_coverage_percent"] < 80:
        raise SystemExit("native source coverage below 80 percent")


if __name__ == "__main__":
    main()
