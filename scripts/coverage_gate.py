#!/usr/bin/env python3
"""
Service-layer coverage floors (W-NFR-007).

`--cov-fail-under=85` guards the aggregate, and an aggregate hides exactly the thing
worth catching: one module's `services.py` rotting to 60% while a well-tested
neighbour carries the average. This reads the `coverage.xml` pytest already wrote and
enforces the floors per file.

Three floors, because the requirement has three halves:

  * every `modules/*/services.py` — **85% statements**;
  * a named few non-service files that carry a whole feature between them and would
    otherwise be measured only by the aggregate — also **85% statements**;
  * `mobilization/scoring.py` — **100% branch**. The MOB-09 deficit score decides
    which communities get help first, and the golden corpus is shared verbatim with
    the mobile repo; an untested branch there is a silent divergence between two
    codebases that must agree.

Usage:
    pytest --cov=modules --cov=common --cov-branch --cov-report=xml
    python scripts/coverage_gate.py [coverage.xml]
"""

from __future__ import annotations

import sys
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

SERVICES_FLOOR = 85.0
#: Non-`services.py` files held to the same statement floor, with the reason. The
#: `endswith("/services.py")` rule below is a good proxy for "where the logic is",
#: but it is only a proxy — a feature that lives in its own module beside a service
#: would otherwise be guarded by the aggregate alone, which is the exact blind spot
#: this gate exists to close.
EXTRA_FLOOR = {
    "forms_engine/display.py": "resolves a submission's payload for review — the whole of what a reviewer reads (FR-W-040)",
}
#: Files whose every branch must be exercised, with the reason it is worth the cost.
BRANCH_100 = {
    "mobilization/scoring.py": "MOB-09 deficit scoring — golden corpus shared verbatim with the mobile repo (W-NFR-007)",
}


def _pct(covered: int, total: int) -> float:
    return 100.0 if total == 0 else round(100.0 * covered / total, 1)


def _classes(report: Path):
    """(filename, element) for every measured file in a coverage.xml."""
    tree = ET.parse(report)
    for cls in tree.getroot().iter("class"):
        yield cls.get("filename") or "", cls


def _counts(cls) -> tuple[int, int, int, int]:
    """(statements_covered, statements, branches_covered, branches) for one file."""
    statements = statements_covered = branches = branches_covered = 0
    for line in cls.iter("line"):
        statements += 1
        if int(line.get("hits", "0")) > 0:
            statements_covered += 1
        if line.get("branch") == "true":
            # e.g. "3/4" — the coverage.py XML writes the taken/total pair here.
            taken, _, total = (line.get("condition-coverage", "") or "").partition("/")
            taken = taken.split("(")[-1] if "(" in taken else taken
            total = total.rstrip(")")
            try:
                covered_here, total_here = int(taken.strip()), int(total.strip())
            except ValueError:
                continue
            branches += total_here
            branches_covered += covered_here
    return statements_covered, statements, branches_covered, branches


def main() -> int:
    report = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "coverage.xml"
    if not report.is_file():
        print(f"No coverage report at {report}. Run pytest with --cov-report=xml first.", file=sys.stderr)
        return 2

    failures: list[str] = []
    checked = 0
    print(f"Service-layer coverage floors (≥{SERVICES_FLOOR:.0f}% statements)")

    for filename, cls in _classes(report):
        normalized = filename.replace("\\", "/")
        statements_covered, statements, branches_covered, branches = _counts(cls)

        # `modules/` is a coverage source root, so filenames arrive as
        # `mobilization/services.py`; a run configured differently may prefix them.
        if normalized.endswith("/services.py"):
            checked += 1
            percentage = _pct(statements_covered, statements)
            module = normalized.removeprefix("modules/").split("/")[0]
            mark = "✓" if percentage >= SERVICES_FLOOR else "✗"
            print(f"  {mark} {module:<14} {percentage:5.1f}%  ({statements_covered}/{statements})")
            if percentage < SERVICES_FLOOR:
                failures.append(f"{normalized} is at {percentage:.1f}% statements, below the {SERVICES_FLOOR:.0f}% service-layer floor.")

        for suffix, reason in EXTRA_FLOOR.items():
            if normalized.endswith(suffix):
                checked += 1
                percentage = _pct(statements_covered, statements)
                mark = "✓" if percentage >= SERVICES_FLOOR else "✗"
                print(f"  {mark} {suffix:<24} {percentage:5.1f}%  ({statements_covered}/{statements})  — {reason}")
                if percentage < SERVICES_FLOOR:
                    failures.append(f"{normalized} is at {percentage:.1f}% statements, below the {SERVICES_FLOOR:.0f}% floor. {reason}")

        for suffix, reason in BRANCH_100.items():
            if normalized.endswith(suffix):
                statement_pct, branch_pct = _pct(statements_covered, statements), _pct(branches_covered, branches)
                mark = "✓" if statement_pct == 100.0 and branch_pct == 100.0 else "✗"
                print(f"  {mark} {suffix:<24} {statement_pct:5.1f}% statements · {branch_pct:5.1f}% branch  — {reason}")
                if statement_pct < 100.0 or branch_pct < 100.0:
                    failures.append(f"{normalized} must be 100% statement AND branch covered; it is at {statement_pct:.1f}%/{branch_pct:.1f}%. {reason}")

    if not checked:
        print("No modules/*/services.py entries found in the report — did the run measure `modules`?", file=sys.stderr)
        return 2

    if failures:
        print("\nCoverage gate failed:", file=sys.stderr)
        for failure in failures:
            print(f"  · {failure}", file=sys.stderr)
        return 1

    print(f"\n{checked} service modules meet the floor.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
