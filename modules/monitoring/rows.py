"""
Living-tracker row mechanism (W-MON-001, FR-W-060) — shared by every tracker.

`apply_row_patch` is the single place a tracker row changes: it enforces
optimistic concurrency on `row_version`, computes a field diff over the kind's
editable columns, writes a `TrackerRowChange` history row + an audit event, and
bumps the row version. A stale `row_version` returns a conflict result carrying
the current server row (the device/UI shows "updated just now" and re-applies —
M-MON01-030). It never raises for a stale version; the caller decides the HTTP
or per-record outcome.
"""

from typing import Optional
from uuid import UUID

from audit.services import AuditService, AuditVerb

from .enums import EDITABLE_COLUMNS, ENTITY_TYPE, TRACKER_OPTION_LISTS
from .models import TrackerRowChange


def _option_code_errors(kind: str, values: dict, *, prefix: str) -> list:
    """Refuse a coded column a value its option list does not have (W-SYS-013).

    Only the columns `TRACKER_OPTION_LISTS` binds, and only values the caller is
    actually writing — see `apply_row_patch`, which passes the *diff* rather than the
    submitted payload, and why that matters.

    The error shape is the wire shape. `code` is `UNKNOWN_OPTION_CODE` and not
    `error_code`, because the handset branches on the two keys differently: it reads
    `errors[].code` for a vocabulary miss (which it can fix by pulling reference data
    and re-pushing) and `errors[].error_code` for `STALE_ROW_VERSION` (which it fixes
    by showing the refreshed row). Both spellings ride the same `errors[]` array and
    `test_the_device_branches_on_two_different_keys_and_both_survive` keeps them apart.

    The column key is named rather than a human label: the web and the handset each
    already hold a label table for these columns, and a third copy here would be one
    more thing to keep in step for a sentence a field worker rarely sees.
    """
    from refdata.services import unknown_option_codes

    bindings = TRACKER_OPTION_LISTS.get(kind) or {}
    unknown = unknown_option_codes(bindings, values)
    errors = []
    for column in sorted(unknown):
        listed = ", ".join(f'"{code}"' for code in unknown[column])
        message = f"{listed} is not an option for {column}." if len(unknown[column]) == 1 else f"{listed} are not options for {column}."
        errors.append(
            {
                "path": f"{prefix}/{column}",
                "code": "UNKNOWN_OPTION_CODE",
                "message": message,
                "detail": f"option list '{bindings[column]}' has no such code",
            }
        )
    return errors


def new_row(row_id: str, row_version: int = 1, source_link: Optional[dict] = None, **columns) -> dict:
    """Build a tracker row with the structural keys every row carries."""
    row = {"row_id": str(row_id), "row_version": int(row_version), "source_link": source_link}
    row.update(columns)
    return row


def find_row(rows: list, row_id) -> Optional[int]:
    target = str(row_id)
    for i, row in enumerate(rows or []):
        if str(row.get("row_id")) == target:
            return i
    return None


def append_row(tracker, kind: str, values: dict, actor, *, source: str = "web") -> dict:
    """Append a new row to a living tracker (W-MON-001). Only the kind's editable
    columns are taken from `values`; the row starts at version 1 with no
    `source_link` (manually added, not seeded). Audited like any row change."""
    from common.mixins import uuid7

    editable = EDITABLE_COLUMNS.get(kind, ())
    columns = {k: v for k, v in (values or {}).items() if k in editable}
    # A new row has no stored value to be handed back, so every coded column it carries
    # is a fresh write and all of them are checked.
    option_errors = _option_code_errors(kind, columns, prefix="values")
    if option_errors:
        return {"success": False, "message": option_errors[0]["message"], "error_code": "VALIDATION_ERROR", "data": {"errors": option_errors}}
    row = new_row(row_id=str(uuid7()), row_version=1, source_link=None, **columns)
    rows = list(tracker.rows or [])
    rows.append(row)
    tracker.rows = rows
    tracker.save(update_fields=["rows", "updated_at"])

    TrackerRowChange.objects.create(
        tracker_kind=kind,
        tracker_id=tracker.id,
        row_id=row["row_id"],
        row_version=1,
        diff={k: {"from": None, "to": v} for k, v in columns.items()},
        source=source,
        created_by=actor if getattr(actor, "pk", None) else None,
    )
    AuditService.record(
        actor=actor,
        verb=AuditVerb.CREATE,
        entity_type=ENTITY_TYPE.get(kind, "monitoring.Tracker"),
        entity_id=tracker.id,
        metadata={"row_id": row["row_id"], "added": True, "source": source},
    )
    return {"success": True, "message": "Row added.", "data": {"row": row}}


def record_seeded_rows(tracker, kind: str, rows: list, actor, *, source: str = "plan_sync") -> None:
    """History entries for rows a plan sync appended, rather than a person typing.

    `append_row` writes a `TrackerRowChange` for every manual row; seeding and
    syncing did not, so a row that arrived from a plan showed an empty history. The
    row-history drawer is the tracker's provenance UI (FR-W-060 step 3), and a row
    that appears from nowhere with nothing behind it reads as a bug to whoever is
    auditing it.

    One `bulk_create` regardless of how many rows arrived, and the same from-`None`
    diff shape `append_row` produces so the drawer renders both identically.
    """
    editable = EDITABLE_COLUMNS.get(kind, ())
    entries = [
        TrackerRowChange(
            tracker_kind=kind,
            tracker_id=tracker.id,
            row_id=row["row_id"],
            row_version=row.get("row_version", 1),
            diff={k: {"from": None, "to": row.get(k)} for k in editable if row.get(k) not in (None, "")},
            source=source,
            created_by=actor if getattr(actor, "pk", None) else None,
        )
        for row in rows or []
        if row.get("row_id")
    ]
    if entries:
        TrackerRowChange.objects.bulk_create(entries)


def apply_row_patch(tracker, kind: str, row_id, row_version, changes: dict, actor, *, source: str = "web") -> dict:
    """Apply a row-scoped update under optimistic concurrency.

    Returns a service-style dict:
      * success   → {"success": True, "data": {"row": <updated row>, "diff": {...}}}
      * not found → {"success": False, "error_code": "NOT_FOUND", ...}
      * stale     → {"success": False, "error_code": "STALE_ROW_VERSION", "data": {"current_row": <server row>}}
    """
    rows = list(tracker.rows or [])
    idx = find_row(rows, row_id)
    if idx is None:
        return {"success": False, "message": "Row not found.", "error_code": "NOT_FOUND"}

    row = dict(rows[idx])
    try:
        expected = int(row_version)
    except (TypeError, ValueError):
        return {"success": False, "message": "A numeric row_version is required.", "error_code": "VALIDATION_ERROR"}

    if int(row.get("row_version", 0)) != expected:
        # Concurrent edit: the server row wins as the base; the client re-applies.
        return {
            "success": False,
            "message": "This row was updated by someone else. Review the current values and re-apply your change.",
            "error_code": "STALE_ROW_VERSION",
            "data": {"current_row": row},
        }

    editable = EDITABLE_COLUMNS.get(kind, ())
    diff: dict[str, dict] = {}
    for key, value in (changes or {}).items():
        if key not in editable:
            continue  # structural or unknown keys are never editable
        if row.get(key) != value:
            diff[key] = {"from": row.get(key), "to": value}
            row[key] = value

    # Coded columns are checked against the live option list — on the **diff**, not on
    # the submitted payload, and that distinction is the whole design.
    #
    # A row seeded before the vocabulary settled, or written by an older client, holds
    # a code the list may no longer have. Validating the payload would make that row
    # uneditable from the very handset that was handed it, and it would fail on
    # `status` — the field the device most wants to change. Checking only values that
    # actually change means "what a device can be handed is what it can write back"
    # holds mechanically, rather than by trusting a client to send changed fields only
    # (nothing enforces that it does).
    #
    # Before any mutation reaches the database: no `save`, no `TrackerRowChange`, no
    # audit event on a refusal.
    option_errors = _option_code_errors(kind, {k: v["to"] for k, v in diff.items()}, prefix="changes")
    if option_errors:
        return {
            "success": False,
            "message": option_errors[0]["message"],
            "error_code": "VALIDATION_ERROR",
            "data": {"errors": option_errors},
        }

    row["row_version"] = expected + 1
    rows[idx] = row
    tracker.rows = rows
    tracker.save(update_fields=["rows", "updated_at"])

    TrackerRowChange.objects.create(
        tracker_kind=kind,
        tracker_id=tracker.id,
        row_id=row["row_id"],
        row_version=row["row_version"],
        diff=diff,
        source=source,
        created_by=actor if getattr(actor, "pk", None) else None,
    )
    AuditService.record(
        actor=actor,
        verb=AuditVerb.UPDATE,
        entity_type=ENTITY_TYPE.get(kind, "monitoring.Tracker"),
        entity_id=tracker.id,
        metadata={"row_id": row["row_id"], "row_version": row["row_version"], "fields": sorted(diff.keys()), "source": source},
    )
    return {"success": True, "message": "Row updated.", "data": {"row": row, "diff": diff}}


#: How many change entries one history read returns, newest first.
#:
#: `TrackerRowChange` is append-only and never pruned — deliberately, even when the
#: tracker that owned the row is deleted — so the tracker-wide read (no `row_id`) grows
#: without limit. Harmless on a web drawer over a young instance; not harmless once a
#: handset on 2G asks for it.
HISTORY_PAGE = 200


def row_history_result(kind: str, tracker_id, row_id=None) -> dict:
    """`row_history` as a service dict, with the row_id validated.

    A malformed `row_id` reaching `TrackerRowChange.row_id` (a `UUIDField`) raised
    `ValidationError` out of the queryset, and with no DRF exception handler configured
    that surfaced as a **500**. It has always been reachable — `?row_id=` is a bare
    query parameter — and it matters now because the handset is about to start calling
    this endpoint with an id it read from its own mirror.
    """
    if row_id is not None and str(row_id) != "":
        try:
            UUID(str(row_id))
        except (TypeError, ValueError):
            return {"success": False, "message": "A row id must be a uuid.", "error_code": "VALIDATION_ERROR"}
    else:
        row_id = None
    return {"success": True, "message": "Row history.", "data": row_history(kind, tracker_id, row_id)}


def row_history(kind: str, tracker_id, row_id=None) -> list:
    """Audited change trail for a tracker (or a single row) — the history drawer source."""
    qs = TrackerRowChange.objects.filter(tracker_kind=kind, tracker_id=tracker_id)
    if row_id is not None:
        qs = qs.filter(row_id=row_id)
    qs = qs.select_related("created_by").order_by("-created_at")[:HISTORY_PAGE]
    out = []
    for change in qs:
        actor = change.created_by
        out.append(
            {
                "row_id": str(change.row_id),
                "row_version": change.row_version,
                "diff": change.diff,
                "source": change.source,
                "actor": (actor.get_full_name() or actor.email) if actor else None,
                "at": change.created_at.isoformat(),
            }
        )
    return out
