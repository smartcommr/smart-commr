"""
Syncapi service layer — the module's public interface (W-BE-001).

The mobile sync contract (architecture §7.1, SRD-M §5):

  * push_batch  — idempotent batch ingest. ≤200 records in one DB transaction,
                  keyed by device_id+batch_no; a retransmit replays the cached
                  response byte-for-byte (P-QA-2). Per-record accept/reject with
                  plain-language reasons; client_uuid → server_id remap (M-DATA-004).
  * pull_schemas / pull_reference / pull_inbox — cursored delta streams (M-DATA-002).

Business logic lives here; cross-module work goes through other modules' services
only (WorkflowService, FormsEngineService, refdata.reference_delta) — never their
models (W-BE-001). Device clocks are untrusted: the device sends captured_at + seq,
the server stamps received_at authoritatively and logs per-session skew.
"""

import logging
from datetime import timedelta
from typing import Any, Optional

from django.db import IntegrityError, transaction
from django.utils import timezone

from common.cursors import decode_cursor, encode_cursor
from forms_engine.services import FormsEngineService
from refdata.services import SETTLEMENT_PAGE_DEFAULT, option_snapshot, reference_delta, settlement_page, settlement_scope_key
from workflow.services import WorkflowService

from .enums import RecordStatus
from .models import Device, SyncBatch

logger = logging.getLogger(__name__)

MAX_BATCH_RECORDS = 200
BATCH_REPLAY_TTL_DAYS = 7


def _authenticated(user: Any) -> bool:
    return user is not None and getattr(user, "is_authenticated", False) and getattr(user, "is_active", False)


def _next_cursor(items: list, current: Optional[str]) -> Optional[str]:
    """Cursor from the last item's (updated_at, id); unchanged when the page is empty."""
    if not items:
        return current
    last = items[-1]
    return encode_cursor(last.get("updated_at"), last.get("id", ""))


def _encode_settlement_cursor(state: dict) -> str:
    """The settlement stream's cursor: opaque base64 over a small JSON object."""
    import base64
    import json

    return base64.urlsafe_b64encode(json.dumps(state, separators=(",", ":")).encode()).decode()


def _decode_settlement_cursor(token: Optional[str]) -> Optional[dict]:
    """Its inverse; None for a missing or malformed token (= start from the top)."""
    if not token:
        return None
    import base64
    import json

    try:
        state = json.loads(base64.urlsafe_b64decode(token.encode()).decode())
    except (ValueError, TypeError):
        return None
    return state if isinstance(state, dict) else None


def _parse_ts(value):
    from django.utils.dateparse import parse_datetime

    if not value:
        return None
    try:
        return parse_datetime(value)
    except (TypeError, ValueError):
        return None


# Page sizes for the three co-cursored inbox streams. They are stated here, in the
# one place that also computes the cursor, because the cursor is only correct if it
# knows which stream filled its page (see `_merged_cursor`). Two of the three were
# previously unbounded, which on the hottest mobile endpoint is its own hazard: a
# ward with a long DIP history returned every day of it on every pull.
#
# The tracker page counts *trackers*, not rows. One tracker fans out to one item per
# row and the cursor is keyed on the tracker's id, so a page boundary drawn mid-
# tracker would advance the cursor past rows it never sent — the same class of loss
# this pagination exists to prevent. `inbox_payload` therefore reports completeness
# itself rather than leaving the caller to infer it from a row count.
_OUTCOME_PAGE = 500
_DIP_PAGE = 50
_TRACKER_PAGE = 100


def _stream_key(item: dict) -> tuple:
    """A co-cursored item's sort key — the (updated_at, id) the cursor encodes."""
    return (item.get("updated_at") or "", item.get("id") or "")


def _merged_cursor(current: Optional[str], *streams: tuple) -> Optional[str]:
    """High-water cursor across several co-cursored streams (inbox: outcomes + DIP
    + tracker rows). Each stream arrives as `(items, complete)`, ascending by
    (updated_at, id).

    The cursor may only advance to a point **every** stream has fully delivered.
    Taking the plain max across streams silently loses data as soon as one of them
    is paged: `list_device_outcomes` caps at `_OUTCOME_PAGE`, so a device with more
    pending outcomes than that gets a truncated list — and if any DIP or tracker row
    in the same response carries a later `updated_at`, the max lands past the
    outcomes that were never sent. The next pull starts after them and they are gone
    for good, with nothing anywhere saying so. A review verdict is the one thing in
    this stream a device cannot re-derive.

    So a truncated stream pins the cursor to its own last item and the other
    streams replay from there. Replay is the cheap side of this trade: outcomes
    apply idempotently and DIP days and tracker rows are upserts, whereas a skipped
    outcome is permanent. Progress is still guaranteed — the pinning stream's own
    high-water advances every pull.
    """
    delivered: list[tuple] = []
    ceilings: list[tuple] = []
    for items, complete in streams:
        if not items:
            continue
        keys = [_stream_key(i) for i in items]
        delivered.extend(keys)
        if not complete:
            ceilings.append(max(keys))
    if not delivered:
        return current
    best = min(ceilings) if ceilings else max(delivered)
    return encode_cursor(best[0], best[1])


class SyncapiService:
    # ---------------------------------------------------------------- push --- #
    @staticmethod
    def push_batch(requester, device_id: str, batch_no: int, records: list, token_device_id: Optional[str] = None, ip=None) -> dict:
        """Ingest a batch idempotently; replay the cached response on retransmit (P-QA-2)."""
        if not _authenticated(requester):
            return {"success": False, "message": "Authentication required.", "error_code": "UNAUTHORIZED"}

        # Device binding (architecture §9.1): the token's device must own the batch.
        if not token_device_id or token_device_id != device_id:
            return {"success": False, "message": "Session is not bound to this device.", "error_code": "FORBIDDEN"}

        if len(records) > MAX_BATCH_RECORDS:
            return {"success": False, "message": f"A batch may carry at most {MAX_BATCH_RECORDS} records.", "error_code": "VALIDATION_ERROR"}

        key = f"{device_id}:{batch_no}"
        cached = SyncBatch.objects.filter(idempotency_key=key).first()
        if cached:
            # Byte-identical replay — identical message + data as the original result.
            return {"success": True, "message": "Batch processed.", "data": cached.response}

        received_at = timezone.now()
        try:
            with transaction.atomic(), option_snapshot():
                device = SyncapiService._bind_device(requester, device_id, received_at)

                results, captured_ats = [], []
                # One read of every vocabulary this batch validates against, instead of
                # one per record. Entered inside the transaction and exited before
                # commit, so it cannot outlive the batch or serve a stale list — and
                # nothing in a submission batch writes option items.
                for rec in sorted(records, key=lambda r: r.get("seq", 0)):
                    captured_at = rec.get("captured_at")
                    if captured_at:
                        captured_ats.append(captured_at)
                    res = WorkflowService.create_submission(
                        requester,
                        {
                            "device_id": device_id,
                            "client_uuid": rec["client_uuid"],
                            "tool_code": rec["tool_code"],
                            "form_version": rec.get("form_version", 1),
                            "payload": rec.get("payload", {}),
                            "project": rec.get("project"),
                            "community": rec.get("community"),
                            "captured_at": captured_at,
                            # A correction's reference to what it replaces (§7.6). Passed
                            # straight through — workflow owns whether it is allowed, since
                            # that is a review-state question, not a transport one.
                            "supersedes": rec.get("supersedes"),
                        },
                    )
                    results.append(SyncapiService._record_result(rec["client_uuid"], res))

                # Server-authoritative clock skew (architecture §7.1): newest capture vs receive.
                clock_skew = None
                if captured_ats:
                    clock_skew = (received_at - max(captured_ats)).total_seconds()
                    device.last_clock_skew_seconds = clock_skew
                    device.save(update_fields=["last_clock_skew_seconds", "updated_at"])
                    logger.info("sync clock skew device=%s batch=%s skew_seconds=%.1f", device_id, batch_no, clock_skew)

                # Full client_uuid → server_id map so cross-tool references resolve (M-DATA-004),
                # including records ingested in earlier batches.
                id_map = WorkflowService.id_map_for_device(device_id)

                response_data = {
                    "batch_no": batch_no,
                    "received_at": received_at.isoformat(),
                    "results": results,
                    "id_map": id_map,
                    "clock_skew_seconds": clock_skew,
                }
                SyncBatch.objects.create(
                    device_id=device_id,
                    batch_no=batch_no,
                    idempotency_key=key,
                    response=response_data,
                    record_count=len(records),
                    received_at=received_at,
                    created_by=requester if getattr(requester, "pk", None) else None,
                )
        except IntegrityError:
            # Concurrent duplicate of the same batch: the winner committed; replay it.
            existing = SyncBatch.objects.filter(idempotency_key=key).first()
            if existing:
                return {"success": True, "message": "Batch processed.", "data": existing.response}
            raise

        return {"success": True, "message": "Batch processed.", "data": response_data}

    @staticmethod
    def _record_result(client_uuid, res: dict) -> dict:
        """Map a create_submission result to a per-record batch outcome."""
        if res.get("success"):
            server_id = (res.get("data") or {}).get("id")
            status = RecordStatus.ACCEPTED if res.get("http_status") == 201 else RecordStatus.DUPLICATE
            return {"client_uuid": str(client_uuid), "server_id": server_id, "status": status, "reason": "", "errors": []}
        errors = (res.get("data") or {}).get("errors", [])
        return {"client_uuid": str(client_uuid), "server_id": None, "status": RecordStatus.REJECTED, "reason": res.get("message", ""), "errors": errors}

    @staticmethod
    def _bind_device(requester, device_id: str, now) -> Device:
        """Lazily bind a device to its owner on first contact; refresh last_seen (M-SYS-005)."""
        user = requester if getattr(requester, "pk", None) else None
        device = Device.objects.filter(device_id=device_id).first()
        if device is None:
            return Device.objects.create(device_id=device_id, user=user, registered_at=now, last_seen_at=now, created_by=user)
        device.user = user or device.user
        device.last_seen_at = now
        device.save(update_fields=["user", "last_seen_at", "updated_at"])
        return device

    @staticmethod
    def purge_expired_batches() -> dict:
        """Delete cached batch responses older than the 7-day replay window."""
        cutoff = timezone.now() - timedelta(days=BATCH_REPLAY_TTL_DAYS)
        deleted, _ = SyncBatch.objects.filter(created_at__lt=cutoff).delete()
        logger.info("purged %s expired sync batches", deleted)
        return {"success": True, "message": f"Purged {deleted} expired batches.", "data": {"deleted": deleted}}

    # --------------------------------------------------------------- pulls --- #
    @staticmethod
    def pull_schemas(requester, cursor: Optional[str] = None) -> dict:
        """Published form-schema deltas the device caches (M-DATA-002, P-QA-5)."""
        since_ts, since_id = decode_cursor(cursor)
        res = FormsEngineService.list_schemas_delta(requester, since_ts=since_ts, since_id=since_id)
        if not res["success"]:
            return res
        items = res["data"]
        return {"success": True, "message": "Schema stream.", "data": {"items": items, "next_cursor": _next_cursor(items, cursor)}}

    @staticmethod
    def pull_reference(requester, cursor: Optional[str] = None, *, settlements_paged: bool = False) -> dict:
        """Geo registries + option lists + (reserved) scoring weight-sets (M-SYS-011).

        `settlements_paged` — the handset asked `?settlements=paged` and pulls them
        from `/sync/settlements` instead (contract §7.19), so they are left out here.
        """
        since_ts, _ = decode_cursor(cursor)
        res = reference_delta(requester, since_ts=since_ts, include_settlements=not settlements_paged)
        if not res["success"]:
            return res
        data = res["data"]
        # Scoring weight-sets + shared deficit constants so mobile computes the
        # same MOB-09 deficit scores as the server (W-BE-011, P-QA-5). Sent on
        # every reference pull (small, version-stamped payload).
        from mobilization.services import WeightSetService

        scoring_weights = WeightSetService.reference_payload()
        # The projects this handset may work in, each with the states it covers
        # (contract §7.8, M-SYS-010). This is FR-M-003's "assigned projects in
        # local reference data" — a new **top-level key** rather than a new
        # `kind` inside `items`, because a handset built against v1 ignores a key
        # it does not know but switches on the `kind` enum it does.
        #
        # Sent whole on every reference pull, like `scoring_weights`: a worker
        # holds a handful of projects, and a delta on a list that small would
        # cost more to get right than it could ever save.
        from identity.services import assigned_projects

        projects = assigned_projects(requester)
        next_cursor = encode_cursor(data["high_water"], "") if data.get("high_water") else cursor
        return {
            "success": True,
            "message": "Reference stream.",
            "data": {
                "items": data["items"],
                "tombstones": data["tombstones"],
                "scoring_weights": scoring_weights,
                "projects": projects,
                "next_cursor": next_cursor,
            },
        }

    @staticmethod
    def pull_settlements(requester, cursor: Optional[str] = None, limit: Optional[int] = None) -> dict:
        """One page of the caller's settlements (contract §7.19, M-SYS-011).

        The cursor carries the keyset position, the deletion high-water and the
        scope key it was issued under. A cursor issued under another scope (the
        worker was re-assigned) is ignored and the stream restarts with
        `reset: true`, telling the device to replace what it holds — a keyset
        cursor alone would step over rows that entered scope with an old
        `updated_at`.
        """
        if not _authenticated(requester):
            return {"success": False, "message": "Authentication required.", "error_code": "UNAUTHORIZED"}
        scope = settlement_scope_key(requester)
        state = _decode_settlement_cursor(cursor)
        reset = state is None or state.get("k") != scope
        if reset:
            state = {}
        try:
            size = int(limit) if limit else SETTLEMENT_PAGE_DEFAULT
        except (TypeError, ValueError):
            size = SETTLEMENT_PAGE_DEFAULT
        res = settlement_page(
            requester,
            since_ts=_parse_ts(state.get("u")),
            since_id=state.get("i", ""),
            deleted_since=_parse_ts(state.get("d")),
            limit=size,
        )
        if not res["success"]:
            return res
        data = res["data"]
        last = data["last"]
        next_state = {
            "u": last[0].isoformat() if last else state.get("u"),
            "i": last[1] if last else state.get("i", ""),
            "d": data["deleted_hw"].isoformat() if hasattr(data["deleted_hw"], "isoformat") else state.get("d"),
            "k": scope,
        }
        return {
            "success": True,
            "message": "Settlement stream.",
            "data": {
                "items": data["items"],
                "tombstones": data["tombstones"],
                "next_cursor": _encode_settlement_cursor(next_state),
                "complete": data["complete"],
                "reset": reset,
            },
        }

    @staticmethod
    def pull_inbox(requester, token_device_id: Optional[str] = None, cursor: Optional[str] = None) -> dict:
        """Review outcomes + remote-wipe flag + (reserved) DIP schedule (M-DATA-002)."""
        if not _authenticated(requester):
            return {"success": False, "message": "Authentication required.", "error_code": "UNAUTHORIZED"}
        if not token_device_id:
            return {"success": False, "message": "Session is not bound to a device.", "error_code": "FORBIDDEN"}

        since_ts, since_id = decode_cursor(cursor)
        res = WorkflowService.list_device_outcomes(requester, token_device_id, since_ts=since_ts, since_id=since_id, limit=_OUTCOME_PAGE)
        if not res["success"]:
            return res
        outcomes = res["data"]
        device = Device.objects.filter(device_id=token_device_id).first()
        # Approved DIP schedules in the device-user's geo/project scope (W-MOB13-030).
        # syncapi is above mobilization in the layers, so it reads via the service.
        from mobilization.services import DIPService

        dip_schedule = DIPService.inbox_payload(requester, since_ts=since_ts, since_id=since_id, limit=_DIP_PAGE)
        # DIP *headers* in scope, every status — the pick list for the field day plan
        # (`mob13_day_plan`, W-MOB13-050). A separate key rather than unapproved items
        # in `dip_schedule`: a shipped handset flattens that array into My Schedule
        # with no status check, because the contract promised only approved plans
        # ride it. A key it does not know, it ignores (contract §7.11).
        dip_plans = DIPService.plans_inbox_payload(requester, since_ts=since_ts, since_id=since_id, limit=_DIP_PAGE)
        # Living-tracker rows in the device-user's scope (M-MON01-010, M-MON03-010).
        # monitoring sits below syncapi in the layers, so this reads down via the service.
        #
        # **One slot per tracker kind.** MON-03's rows are not appended to
        # `tracker_rows`: a shipped handset reads that array with no discriminator, so
        # transition rows would surface inside its Implementation Plan and its edits
        # would be pushed back under MON-01's tool_code and refused. A new top-level
        # key is ignored by a client that does not know it (contract §7.8, §7.11).
        from monitoring.services import ImplementationTrackerService, TransitionTrackerService

        tracker_rows, trackers_complete = ImplementationTrackerService.inbox_payload(requester, since_ts=since_ts, since_id=since_id, limit=_TRACKER_PAGE)
        transition_rows, transition_complete = TransitionTrackerService.inbox_payload(requester, since_ts=since_ts, since_id=since_id, limit=_TRACKER_PAGE)
        return {
            "success": True,
            "message": "Inbox stream.",
            "data": {
                "outcomes": outcomes,
                "wipe": bool(device and device.wipe_requested),
                "dip_schedule": dip_schedule,
                "dip_plans": dip_plans,
                "tracker_rows": tracker_rows,
                "transition_rows": transition_rows,
                # One cursor spans every co-cursored stream (outcomes + DIP + both
                # trackers), and a stream that filled its page pins it — see
                # _merged_cursor. A fourth stream is one more `(items, complete)` pair;
                # it was written variadic for exactly this.
                "next_cursor": _merged_cursor(
                    cursor,
                    (outcomes, len(outcomes) < _OUTCOME_PAGE),
                    (dip_schedule, len(dip_schedule) < _DIP_PAGE),
                    (dip_plans, len(dip_plans) < _DIP_PAGE),
                    (tracker_rows, trackers_complete),
                    (transition_rows, transition_complete),
                ),
            },
        }
