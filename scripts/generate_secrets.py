#!/usr/bin/env python3
"""
Fill `envs/.env` with strong secrets, in place (SAD §8.3 — "generation script for
strong defaults, nothing in images or repos").

    python3 scripts/generate_secrets.py            # envs/.env
    python3 scripts/generate_secrets.py --file X   # somewhere else
    python3 scripts/generate_secrets.py --force    # replace secrets that already look set

Only ever touches the keys listed below, and by default only those still holding a
placeholder — running it twice must not invalidate a live instance's sessions or lock
it out of its own database. Everything else in the file (hosts, endpoints, mail) is
yours to edit.
"""

from __future__ import annotations

import argparse
import re
import secrets
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

#: key → generator. Postgres and MinIO get alphanumerics: both appear inside URLs and
#: shell-quoted compose variables, where `/` and `+` have caused more outages than
#: their extra entropy has ever prevented.
ALNUM = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"
GENERATORS = {
    "SECRET_KEY": lambda: secrets.token_urlsafe(50),
    "PGPASSWORD": lambda: "".join(secrets.choice(ALNUM) for _ in range(32)),
    "POSTGRES_PASSWORD": None,  # mirrors PGPASSWORD — the db image reads this one
    "MINIO_ACCESS_KEY": lambda: "commr" + "".join(secrets.choice(ALNUM) for _ in range(11)),
    "MINIO_SECRET_KEY": lambda: "".join(secrets.choice(ALNUM) for _ in range(40)),
}

#: Values that mean "nobody has set this yet".
PLACEHOLDERS = {"", "change-me-in-production", "changeme", "postgres", "minioadmin", "secret", "password"}


def looks_unset(value: str) -> bool:
    return value.strip().strip("\"'") in PLACEHOLDERS


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--file", default=str(ROOT / "envs/.env"), help="env file to update (default: envs/.env)")
    parser.add_argument("--force", action="store_true", help="regenerate even where a real-looking secret is already set")
    args = parser.parse_args()

    path = Path(args.file)
    if not path.is_file():
        print(f"{path} does not exist — copy envs/.env.example to it first.", file=sys.stderr)
        return 66

    text = path.read_text()
    written, skipped = [], []

    for key, generate in GENERATORS.items():
        if generate is None:
            continue
        match = re.search(rf"^{key}=(.*)$", text, re.M)
        current = match.group(1) if match else ""
        if match and not args.force and not looks_unset(current):
            skipped.append(key)
            continue
        value = generate()
        text = re.sub(rf"^{key}=.*$", f"{key}={value}", text, flags=re.M) if match else text.rstrip("\n") + f"\n{key}={value}\n"
        written.append(key)

    # Keep the pairs that must agree, agreeing.
    #
    # Django reads DB_NAME/PGUSER/PGPASSWORD; the postgres *image* reads
    # POSTGRES_DB/POSTGRES_USER/POSTGRES_PASSWORD to decide what to create on first
    # boot. Mirroring only the password — as this script first did — left an instance
    # whose server came up healthy and whose app could not find its database:
    # `FATAL: database "smart_commr" does not exist`, on a real deployment. All three
    # are mirrored now.
    for django_key, image_key in (("PGPASSWORD", "POSTGRES_PASSWORD"), ("DB_NAME", "POSTGRES_DB"), ("PGUSER", "POSTGRES_USER")):
        source = re.search(rf"^{django_key}=(.*)$", text, re.M)
        if not source:
            continue
        line = f"{image_key}={source.group(1)}"
        text = re.sub(rf"^{image_key}=.*$", line, text, flags=re.M) if re.search(rf"^{image_key}=", text, re.M) else text.rstrip("\n") + f"\n{line}\n"

    path.write_text(text)
    path.chmod(0o600)  # secrets are not world-readable, even on a single-tenant host

    print(f"✓ {path} (mode 600)")
    if written:
        print(f"  generated: {', '.join(written)}")
    if skipped:
        print(f"  kept:      {', '.join(skipped)}  (already set — use --force to replace)")
    print("\nBack this file up separately from your data backups; scripts/backup.sh deliberately excludes it.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
