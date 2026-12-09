#!/usr/bin/env python3
"""Fail closed when pre-release roadmap acceptance is incomplete."""
import argparse
import re
from pathlib import Path

MINIMUM_ITEMS = {1: 4, 2: 4, 3: 4, 4: 4, 5: 4, 6: 3}


def readiness_blockers(markdown):
    sections = {}
    for section in re.split(r"^## ", markdown, flags=re.MULTILINE)[1:]:
        heading, _, body = section.partition("\n")
        match = re.match(r"Phase ([1-7])\b", heading)
        if not match:
            continue
        phase = int(match.group(1))
        if phase in sections:
            raise ValueError(f"duplicate phase {phase}")
        sections[phase] = body
    blockers = []
    for phase, minimum in MINIMUM_ITEMS.items():
        items = re.findall(r"^- \[([ xX])\] (.+)$", sections.get(phase, ""), re.MULTILINE)
        if len(items) < minimum:
            blockers.append(f"phase {phase} has {len(items)} of at least {minimum} acceptance items")
        for status, item in items:
            if status.lower() != "x":
                blockers.append(f"phase {phase}: {item}")
    return blockers


def check_readiness(markdown):
    blockers = readiness_blockers(markdown)
    if blockers:
        raise ValueError("\n".join(blockers))
    return True


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("roadmap", nargs="?", type=Path, default=Path("PRODUCTION_ROADMAP.md"))
    args = parser.parse_args()
    try:
        check_readiness(args.roadmap.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        parser.exit(1, f"Release readiness blocked: {exc}\n")
    print("Pre-release roadmap checklist passed; runtime and scan gates remain required")


if __name__ == "__main__":
    main()
