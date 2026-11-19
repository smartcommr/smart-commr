#!/usr/bin/env python3
"""
Licence audit (P-ADR-009) — every dependency must be redistributable under Apache-2.0.

The platform is Apache-2.0 and eHA (and downstream adopters) redistribute it, so a
copyleft dependency sneaking into `requirements.txt` or `package.json` is a release
blocker, not a style nit. This runs in CI on every push.

Three surfaces, because the project ships three kinds of third-party artifact:

  * **Python** — installed distributions, read through `importlib.metadata` (no extra
    dependency: a licence auditor that needs a licence-audited dependency of its own
    is a poor joke).
  * **JavaScript** — `frontend/node_modules`, read straight from each package.json.
  * **AI models** — *not* bundled (they are pulled at runtime, P-ADR-006), but the
    weights are still redistributed by whoever mirrors them for a bandwidth-poor
    deployment. Each model this instance can be configured to pull must be declared
    below with its licence, so changing `AI_TEXT_MODEL` to something un-audited fails
    the build rather than quietly shipping.

Usage:
    python scripts/licence_audit.py              # everything
    python scripts/licence_audit.py --python     # one surface at a time
    python scripts/licence_audit.py --json       # machine-readable summary
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from importlib import metadata
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# Permissive licences that may be redistributed inside an Apache-2.0 product.
ALLOWED_PATTERNS = (
    r"\bapache\b",
    r"\bmit\b",
    r"\bbsd\b",
    r"\bisc\b",
    r"\bpython software foundation\b",
    r"\bpsf\b",
    r"\bzope public\b",
    r"\bunlicense\b",
    r"\bcc0\b",
    r"\bmpl[- ]?2",  # file-level copyleft — compatible when unmodified
    r"\bhistorical permission notice\b",
    r"\bblueoak\b",
    r"\bzlib\b",
    r"\bwtfpl\b",
    r"\bcc-by-(3|4)",
    r"\bofl\b",  # fonts
    r"\bpostgresql\b",
    r"\bexpat\b",  # the Expat licence *is* MIT, spelled the old way
    r"\bpython-2\.0\b",
    r"\b0bsd\b",
)

# Copyleft that would infect redistribution. Checked first — "LGPL" contains "GPL",
# so order and word boundaries both matter.
FORBIDDEN_PATTERNS = (
    r"\bagpl\b",
    r"\bgpl-?[23]?\b(?!.*classpath)",
    r"\bgnu general public\b",
    r"\bsspl\b",
    r"\bbusl\b",
    r"\bcommons clause\b",
    r"\bproprietary\b",
)

# Packages whose published metadata is absent, ambiguous, or multi-licensed, adjudicated
# by hand. An entry here **forces the verdict to ok**, so each one carries the licence we
# rely on and the reason — that sentence is the entire value of the exception, and the
# next person to touch this list should be able to re-check it without re-deriving it.
#
# The pattern to notice: the copyleft entries below are all *weak* copyleft on the
# library itself (LGPL/MPL), consumed unmodified through a stable interface. That does
# not infect Apache-2.0 redistribution of our own code; strong copyleft (GPL/AGPL) would,
# and there is deliberately none in the tree.
PYTHON_EXCEPTIONS: dict[str, tuple[str, str]] = {
    "pyphen": ("MPL-1.1", "Tri-licensed GPL-2.0+ / LGPL-2.1+ / MPL-1.1 — we take the MPL-1.1 branch, unmodified (WeasyPrint hyphenation)."),
    "psycopg2-binary": (
        "LGPL-3.0-or-later WITH OpenSSL-exception",
        "Weak copyleft, dynamically linked and unmodified; the standard Django/Postgres driver. Replaceable by the user, so redistribution is unaffected.",
    ),
    "python-crontab": ("LGPL-3.0-or-later", "Weak copyleft, unmodified, pulled in transitively by django-celery-beat's schedule parsing."),
    "python-dateutil": ("Apache-2.0", "Published as 'Dual License' — Apache-2.0 OR BSD-3-Clause; we take Apache-2.0."),
    "ptyprocess": ("ISC", "No licence in the wheel metadata; upstream LICENSE is ISC. Dev-only (pexpect ← ipython)."),
}

# AI models the instance may be configured to pull (P-ADR-009, SAD §13.1). Placeholders
# until eHA's benchmark picks the finalists — the point of the gate is that the choice
# cannot change without this file changing with it.
MODEL_LICENCES = {
    "qwen2.5:7b-instruct-q4_K_M": "Apache-2.0",
    "qwen2.5vl:7b": "Apache-2.0",
    "qwen2.5vl:3b": "Apache-2.0",
    "llama3.1:8b-instruct-q4_K_M": "Llama-3.1-Community",  # NOT Apache-compatible
    "mistral:7b-instruct": "Apache-2.0",
}
MODEL_ALLOWED = {"Apache-2.0", "MIT", "BSD-3-Clause"}


def _verdict(licence: str) -> str:
    """`ok` | `forbidden` | `unknown` for one licence string."""
    text = (licence or "").lower()
    if not text or text in {"unknown", "none"}:
        return "unknown"
    for pattern in FORBIDDEN_PATTERNS:
        if re.search(pattern, text):
            return "forbidden"
    for pattern in ALLOWED_PATTERNS:
        if re.search(pattern, text):
            return "ok"
    return "unknown"


def _python_licence(dist) -> str:
    meta = dist.metadata
    # PEP 639 first, then the legacy free-text field, then the classifiers.
    for key in ("License-Expression", "License"):
        value = meta.get(key)
        if value and len(value) < 200 and "\n" not in value:
            return value
    classifiers = [c for c in (meta.get_all("Classifier") or []) if c.startswith("License ::")]
    return "; ".join(c.split("::")[-1].strip() for c in classifiers)


def audit_python() -> list[dict]:
    rows = []
    for dist in metadata.distributions():
        name = (dist.metadata.get("Name") or "").strip()
        if not name:
            continue
        reviewed = PYTHON_EXCEPTIONS.get(name.lower())
        if reviewed:
            licence, reason = reviewed
            rows.append({"surface": "python", "name": name, "version": dist.version, "licence": licence, "verdict": "ok", "reviewed": reason})
            continue
        licence = _python_licence(dist)
        rows.append({"surface": "python", "name": name, "version": dist.version, "licence": licence or "UNKNOWN", "verdict": _verdict(licence)})
    return sorted(rows, key=lambda r: r["name"].lower())


def _node_packages(node_modules: Path):
    """Every installed package directory, including one level of @scope."""
    for entry in sorted(node_modules.iterdir()):
        if entry.name.startswith(".") or not entry.is_dir():
            continue
        if entry.name.startswith("@"):
            yield from (child for child in sorted(entry.iterdir()) if child.is_dir())
        else:
            yield entry


def audit_node() -> list[dict]:
    node_modules = ROOT / "frontend" / "node_modules"
    if not node_modules.is_dir():
        print("· frontend/node_modules is absent — run `make fe-install` first (skipping JS)", file=sys.stderr)
        return []
    rows = []
    for package_dir in _node_packages(node_modules):
        manifest = package_dir / "package.json"
        if not manifest.is_file():
            continue
        try:
            data = json.loads(manifest.read_text(encoding="utf-8"))
        except (ValueError, OSError):
            continue
        licence = data.get("license") or data.get("licence") or ""
        if isinstance(licence, dict):
            licence = licence.get("type", "")
        if not licence and isinstance(data.get("licenses"), list):
            licence = "; ".join(entry.get("type", "") for entry in data["licenses"] if isinstance(entry, dict))
        rows.append({"surface": "node", "name": data.get("name") or package_dir.name, "version": data.get("version", ""), "licence": licence or "UNKNOWN", "verdict": _verdict(licence)})
    return sorted(rows, key=lambda r: r["name"].lower())


def audit_models() -> list[dict]:
    """The models this checkout would pull if the AI tier were switched on."""
    import os

    configured = {
        os.getenv("AI_TEXT_MODEL", "qwen2.5:7b-instruct-q4_K_M"),
        os.getenv("AI_VISION_MODEL", "qwen2.5vl:7b"),
    }
    rows = []
    for tag in sorted(configured):
        licence = MODEL_LICENCES.get(tag)
        if licence is None:
            verdict, licence = "unknown", "UNDECLARED"
        else:
            verdict = "ok" if licence in MODEL_ALLOWED else "forbidden"
        rows.append({"surface": "model", "name": tag, "version": "", "licence": licence, "verdict": verdict})
    return rows


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--python", action="store_true", help="audit Python distributions only")
    parser.add_argument("--node", action="store_true", help="audit frontend/node_modules only")
    parser.add_argument("--models", action="store_true", help="audit the configured AI models only")
    parser.add_argument("--json", action="store_true", help="print the full result as JSON")
    args = parser.parse_args()

    everything = not (args.python or args.node or args.models)
    rows: list[dict] = []
    if args.python or everything:
        rows += audit_python()
    if args.node or everything:
        rows += audit_node()
    if args.models or everything:
        rows += audit_models()

    forbidden = [r for r in rows if r["verdict"] == "forbidden"]
    unknown = [r for r in rows if r["verdict"] == "unknown"]

    if args.json:
        print(json.dumps({"rows": rows, "forbidden": forbidden, "unknown": unknown}, indent=2))
    else:
        by_surface: dict[str, int] = {}
        for row in rows:
            by_surface[row["surface"]] = by_surface.get(row["surface"], 0) + 1
        print("Licence audit (P-ADR-009) — Apache-2.0 redistribution")
        print("  " + " · ".join(f"{count} {surface}" for surface, count in sorted(by_surface.items())))
        for row in forbidden:
            print(f"  ✗ FORBIDDEN  {row['surface']:6} {row['name']} {row['version']} — {row['licence']}")
        for row in unknown:
            print(f"  ? UNKNOWN    {row['surface']:6} {row['name']} {row['version']} — {row['licence']}")
        if not forbidden and not unknown:
            print("  ✓ every dependency is redistributable under Apache-2.0")

    if forbidden:
        print(f"\n{len(forbidden)} dependency licence(s) cannot be redistributed under Apache-2.0.", file=sys.stderr)
        return 1
    if unknown:
        print(
            f"\n{len(unknown)} dependency licence(s) could not be determined. Check each one and either "
            f"add it to PYTHON_EXCEPTIONS/MODEL_LICENCES with the licence you verified, or drop the dependency.",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
