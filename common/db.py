"""
Database helpers shared across modules.

`assert_constraints()` exists because of a Django/PostgreSQL detail that silently
disarms a whole class of error handling: **Django creates foreign-key constraints
`DEFERRABLE INITIALLY DEFERRED`**. A row referencing a geo id that does not exist
therefore saves without complaint, and the violation is raised at `COMMIT` — after
the service's `except IntegrityError` has been passed by, and often after the object
has already been serialized (which fails first, with `DoesNotExist`).

The effect is that a request the service meant to answer with a polite
`VALIDATION_ERROR` becomes a 500, and — worse, on the materializer paths — a stale
geo reference in a mobile payload takes down the *reviewer's approval transaction*
instead of degrading to a record with its geo fields cleared.

Call this inside a savepoint, right after the save whose references you want checked:

    try:
        with transaction.atomic():          # savepoint, so a failure rolls back cleanly
            obj.save()
            assert_constraints()            # deferred FKs are validated HERE
    except IntegrityError:
        return {"success": False, "message": "Invalid geo reference.", "error_code": "VALIDATION_ERROR"}

The savepoint matters as much as the check: without it the aborted transaction
poisons every query that follows, including the one that writes the audit row.
"""

from django.db import connection


def assert_constraints() -> None:
    """Validate deferred constraints now, raising `IntegrityError` if any fail.

    On PostgreSQL this issues `SET CONSTRAINTS ALL IMMEDIATE` and restores the
    deferred mode afterwards; on backends without deferred constraints it is a
    no-op, so callers need no branching (the test suite and production both run
    Postgres — P-ADR-010 — but nothing here depends on that).
    """
    connection.check_constraints()
