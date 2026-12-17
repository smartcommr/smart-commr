"""Input + output serializers for syncapi (the mobile sync contract, SRD-M §5).

Input serializers validate the batch push body; output serializers document the
frozen response shapes so `make openapi` emits a typed slice for the Flutter team.
"""

from rest_framework import serializers


# --------------------------------------------------------------------------- #
# Push input
# --------------------------------------------------------------------------- #
class SyncRecordSerializer(serializers.Serializer):
    """One captured tool record in a batch (identified by device_id + client_uuid)."""

    client_uuid = serializers.UUIDField()
    tool_code = serializers.CharField(max_length=64)
    form_version = serializers.IntegerField(required=False, default=1, min_value=1)
    payload = serializers.JSONField(required=False, default=dict)
    project = serializers.UUIDField(required=False, allow_null=True)
    community = serializers.UUIDField(required=False, allow_null=True)
    captured_at = serializers.DateTimeField(required=False, allow_null=True)  # device clock (display)
    seq = serializers.IntegerField(required=False, default=0)  # monotonic device ordering
    # The `client_uuid` of a record this one corrects (contract §7.6, M-MOB05-040).
    # Optional, and optional is the whole point: a client that never sends it behaves
    # exactly as before, so the server can ship this ahead of the app.
    supersedes = serializers.UUIDField(required=False, allow_null=True)


class SyncBatchSerializer(serializers.Serializer):
    device_id = serializers.CharField(max_length=128)
    batch_no = serializers.IntegerField(min_value=0)
    records = SyncRecordSerializer(many=True)


# --------------------------------------------------------------------------- #
# Output (documentation of the frozen response shapes)
# --------------------------------------------------------------------------- #
class SyncRecordResultSerializer(serializers.Serializer):
    client_uuid = serializers.UUIDField()
    server_id = serializers.UUIDField(allow_null=True)
    status = serializers.CharField()  # accepted | duplicate | rejected
    reason = serializers.CharField(allow_blank=True)
    errors = serializers.ListField(child=serializers.DictField(), required=False)


class SyncBatchResponseSerializer(serializers.Serializer):
    batch_no = serializers.IntegerField()
    received_at = serializers.DateTimeField()
    results = SyncRecordResultSerializer(many=True)
    id_map = serializers.DictField(child=serializers.UUIDField())
    clock_skew_seconds = serializers.FloatField(allow_null=True)


class SyncSchemaStreamSerializer(serializers.Serializer):
    items = serializers.ListField(child=serializers.DictField())
    next_cursor = serializers.CharField(allow_null=True)


class SyncReferenceStreamSerializer(serializers.Serializer):
    items = serializers.ListField(child=serializers.DictField())
    tombstones = serializers.ListField(child=serializers.DictField())
    scoring_weights = serializers.ListField(child=serializers.DictField())
    # The projects this session is assigned to, each with the states it covers
    # (contract §7.8, W-SYS-024). A top-level key rather than a new `kind` inside
    # `items`: a v1 handset ignores a key it does not know, but switches on the
    # `kind` enum it does.
    projects = serializers.ListField(child=serializers.DictField())
    next_cursor = serializers.CharField(allow_null=True)


class SyncSettlementStreamSerializer(serializers.Serializer):
    """`/sync/settlements` (contract §7.19): one keyset page of the caller's settlements."""

    items = serializers.ListField(child=serializers.DictField())
    tombstones = serializers.ListField(child=serializers.DictField())
    next_cursor = serializers.CharField()
    # False while more pages remain: call again with `next_cursor` until true.
    complete = serializers.BooleanField()
    # True when this page starts the stream over (no cursor, or a cursor issued
    # under a scope the caller no longer has): replace held settlements, don't merge.
    reset = serializers.BooleanField()


class SyncInboxStreamSerializer(serializers.Serializer):
    outcomes = serializers.ListField(child=serializers.DictField())
    wipe = serializers.BooleanField()
    dip_schedule = serializers.ListField(child=serializers.DictField())
    # DIP headers in scope, every status — the field day plan's pick list (§7.15).
    dip_plans = serializers.ListField(child=serializers.DictField())
    # MON-01 living-tracker rows (contract §7.3). The endpoint has returned these
    # since phase 16; only this declaration was missing, so the typed slice — and
    # therefore any generated client — dropped a field the contract specifies. These
    # output serializers exist precisely so the frozen response shapes are
    # documented, which means an undeclared key is a contract defect, not a cosmetic
    # omission.
    tracker_rows = serializers.ListField(child=serializers.DictField())
    transition_rows = serializers.ListField(child=serializers.DictField())
    next_cursor = serializers.CharField(allow_null=True)
