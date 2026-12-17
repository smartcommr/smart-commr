"""
Refdata service layer — the module's public interface (W-BE-001).

Reads (dropdowns, registries) are available to any authenticated user and are
geo-scoped via identity.scope_queryset. Writes require `manage_reference_data`.
Reference rules (W-SYS-011/013):
  * hard delete only when nothing references an entry; otherwise deactivate;
  * `is_system` entries are relabel-only — never deactivated or deleted;
  * an OptionItem's `code` is immutable once a submission references it.

Cross-module references (a community's state, a submission's option code) live in
higher modules that cannot be imported here; they register a checker via
`register_reference_checker` so `reference_count` stays accurate as phases land.
"""

import contextlib
import contextvars
import logging
import re
from collections import defaultdict
from typing import Any, Callable, Optional
from uuid import UUID

from django.db import IntegrityError, transaction
from django.db.models import Max, ProtectedError, Q
from django.utils.text import slugify

from audit.services import AuditService, AuditVerb
from identity.enums import Permission
from identity.services import authorize, geo_scope_reference_count, scope_queryset

from .models import (
    LGA,
    Country,
    ExternalOrganization,
    HealthFacility,
    OptionItem,
    OptionList,
    ReferenceDeletion,
    RegulatoryAuthority,
    Settlement,
    State,
    Ward,
)

logger = logging.getLogger(__name__)

#: Dash characters a keyboard or word processor produces that `slugify` would drop
#: rather than fold to "-" (en dash, em dash, figure dash, minus sign, non-breaking
#: hyphen). See `derive_code`.
_ASCII_DASHES = re.compile("[‐‑‒–—―−]")

#: The two code conventions `derive_code` mints in, because the two registries it
#: serves already have two different ones and neither is ours to change.
#:
#: `UPPER_HYPHEN` is geography and the flat registries: the vendored openadmindata
#: dataset ships `NG001`/`NG020032`, the seeded authorities are `CAC`/`PENCOM`, and
#: the DHIS2 middleware keys org units on these — so a locally-minted
#: `NG020032-RURUM` reads as an extension of that dataset, which is the point.
#:
#: `LOWER_SNAKE` is option items: 286 of Appendix A's 290 seeded item codes are
#: `hard_to_reach` (the other four are bare numeric ranges like `1-5`), and both
#: sides of the sync contract carry the code rather than the label — the reference
#: stream, submission payloads, JSON-Schema `enum`s, exports. Minting
#: `HARD-TO-REACH` next to those made an admin's own additions look like a
#: different species of value everywhere a code is visible.
UPPER_HYPHEN = "upper-hyphen"
LOWER_SNAKE = "lower-snake"


# --------------------------------------------------------------------------- #
# Reference counting
# --------------------------------------------------------------------------- #
_EXTERNAL_CHECKERS: dict[str, list[Callable[[Any], int]]] = defaultdict(list)
#: Checkers too costly for every row of a list (a scan of submission JSON); they run
#: only when a delete is asked for, which is the one place a miss would lose data.
_DEEP_CHECKERS: dict[str, list[Callable[[Any], int]]] = defaultdict(list)

# Intra-refdata parent→children relations that count as references.
_CHILD_ACCESSORS: dict[str, list[str]] = {
    "Country": ["states"],
    "State": ["lgas"],
    "LGA": ["wards", "health_facilities"],
    "Ward": ["settlements"],
}

# Geo levels a user's geo-scope assignment can pin (identity holds soft ids, so no FK
# protects them — a deleted ward would leave a scope pointing at nothing).
_GEO_SCOPE_LEVELS: dict[str, str] = {"State": "state", "LGA": "lga", "Ward": "ward"}


def register_reference_checker(model_name: str, fn: Callable[[Any], int], *, deep: bool = False) -> None:
    """Let a higher module report how a refdata row is referenced (e.g. submissions).

    `deep=True` marks a checker too slow to run per listed row; it is consulted only
    before a delete, so the list's `referenced_count` may undercount but a delete never
    removes a row something still points at.
    """
    (_DEEP_CHECKERS if deep else _EXTERNAL_CHECKERS)[model_name].append(fn)


def reference_count(obj: Any, *, deep: bool = False) -> int:
    """How many rows depend on this entry (intra-refdata children + external checkers)."""
    name = type(obj).__name__
    total = 0
    for accessor in _CHILD_ACCESSORS.get(name, []):
        total += getattr(obj, accessor).count()
    if name in _GEO_SCOPE_LEVELS:
        total += geo_scope_reference_count(_GEO_SCOPE_LEVELS[name], obj.id)
    for fn in _EXTERNAL_CHECKERS.get(name, []):
        total += fn(obj)
    if deep:
        for fn in _DEEP_CHECKERS.get(name, []):
            total += fn(obj)
    return total


#: The sync stream's name for each deletable kind (`reference_delta`'s `kind`).
_SYNC_KINDS: dict[str, str] = {
    "Country": "country",
    "State": "state",
    "LGA": "lga",
    "Ward": "ward",
    "Settlement": "settlement",
    "RegulatoryAuthority": "regulatory-authority",
    "ExternalOrganization": "organization",
    "HealthFacility": "health-facility",
    "OptionList": "option_list",
}


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
#: How wide an option item's `code` can be.
#:
#: Published on the service interface because the modules that *store* one cannot
#: ask the model (W-BE-001) — and sizing such a column to today's longest seeded
#: code instead is precisely how `Stakeholder.age_category` ended up holding 8
#: characters against `65_plus_years`, and an approval ended as a 500 rather than
#: a validation error (mobilization 0010).
OPTION_CODE_MAX_LENGTH: int = OptionItem._meta.get_field("code").max_length


def option_list_codes() -> set:
    """Codes of all option lists — consumed by forms_engine's rendering
    contract validator to check `options.source == "option_list"` references."""
    return set(OptionList.objects.values_list("code", flat=True))


def option_item_codes(list_codes=None) -> dict:
    """list code -> the item codes it can emit.

    This is the **validation truth** for an option-list-bound field's codes
    (W-SYS-013). A published document used to pin them in a JSON-Schema `enum`, so a
    code an admin added afterwards was refused and a code they retired was still
    accepted; `forms_engine.bound_options` checks against this instead.

    **Inactive items are included, deliberately** — the same reason `option_labels`
    includes them. A submission captured before an option was retired must still
    validate, and a queued draft must not flip to needs-attention because an admin
    tidied a vocabulary. Whether an option may be *chosen* is the renderer's
    business, and it filters on `active`.

    `list_codes` narrows the query to the lists a document actually binds: `validate`
    runs per record over batches of up to 200, and building sets for all sixty lists
    each time is work nobody asked for; `option_snapshot()` narrows it further, to one
    read per batch instead of one per record.
    """
    wanted = set(list_codes) if list_codes is not None else None
    snapshot = _OPTION_SNAPSHOT.get()
    if snapshot is not None and wanted is not None:
        missing = wanted - snapshot.keys()
        if missing:
            # A list absent from the instance must memoize as absent, or every record
            # in the batch re-queries for it. `_read_option_codes` omits it entirely,
            # so seed the misses first and let the read overwrite what it finds.
            snapshot.update({code: None for code in missing})
            snapshot.update(_read_option_codes(missing))
        return {code: codes for code, codes in ((c, snapshot[c]) for c in wanted) if codes is not None}
    return _read_option_codes(wanted)


def _read_option_codes(list_codes) -> dict:
    from django.db.models import Prefetch

    lists = OptionList.objects.all()
    if list_codes is not None:
        lists = lists.filter(code__in=list(list_codes))
    lists = lists.prefetch_related(Prefetch("items", queryset=OptionItem.objects.only("code", "option_list_id")))
    return {row.code: {item.code for item in row.items.all()} for row in lists}


_OPTION_SNAPSHOT: "contextvars.ContextVar[Optional[dict]]" = contextvars.ContextVar("refdata_option_snapshot", default=None)


@contextlib.contextmanager
def option_snapshot():
    """Reuse one option-code read across a batch of validations.

    `syncapi` pushes up to 200 records in one transaction and validates every one, so
    without this the same unchanging vocabulary is read 200 times. Every caller of
    `option_item_codes(list_codes)` inside the `with` is served from the snapshot —
    forms_engine's bound-field pass, the plan grids and the tracker rows alike.

    A `ContextVar` rather than `django.core.cache`, for two reasons: the test suite
    clears the Django cache between tests, so a cached snapshot there would be a
    coin-flip; and a process-lifetime cache over admin-editable data is precisely the
    bug W-SYS-013 exists to prevent. This snapshot cannot outlive the `with`, the batch
    enters it inside its own transaction, and nothing in a submission batch writes
    option items — so it cannot serve a stale vocabulary.

    It lived in `forms_engine.services` until phase 31 and had no caller at all, which
    is why it moved: down here every module that validates against a vocabulary can
    reach it, and the batch that needed it can finally enter it.
    """
    token = _OPTION_SNAPSHOT.set({})
    try:
        yield
    finally:
        _OPTION_SNAPSHOT.reset(token)


def unknown_option_codes(bindings: dict, values: dict) -> dict:
    """`{field: [codes the list does not have]}` for a flat `{field: value}` mapping.

    The one place the option-code policy lives, because it had grown two hand-written
    copies (`forms_engine._bound_option_errors`, `plan_schemas._option_code_errors`)
    and a third is how a policy drifts. Callers own the *shape* of their errors — a
    payload path, a (row, column), a `changes/<column>` — and this owns the *rule*:

    * **Blank is unanswered, not invalid.** `""`, `None` and `[]` defer to whatever
      requiredness the caller's schema declares; a cleared select writes `""`.
    * **A bool is a `yes_no` answer, not a code.** Skipped rather than stringified
      into `"True"`, which no list has ever contained.
    * **A list is a multi-select**; every element is checked.
    * **Fail closed on a list that exists, open on a list that does not.** An unknown
      *list* means the vocabulary was never seeded on this instance, and refusing then
      would make every validation on a fresh install a wall of errors. What makes that
      safe is the other end: `validate_render` refuses to publish a document naming an
      unknown list, and `delete_list` refuses to remove one a published document binds,
      so "absent" can only mean "never seeded", never "deleted underneath a live form".
    * **Inactive codes are accepted**, because `option_item_codes` includes them on
      purpose — a value captured before an option was retired stays valid.
    """
    if not bindings or not isinstance(values, dict):
        return {}
    known = option_item_codes(set(bindings.values()))
    out: dict[str, list] = {}
    for field, list_code in bindings.items():
        raw = values.get(field)
        if raw is None or raw == "" or raw == [] or isinstance(raw, bool):
            continue
        allowed = known.get(list_code)
        if not allowed:
            continue
        candidates = raw if isinstance(raw, list) else [raw]
        bad = [str(v) for v in candidates if not isinstance(v, bool) and str(v) and str(v) not in allowed]
        if bad:
            out[field] = bad
    return out


def derive_code(name: str, *, prefix: str = "", taken: Callable[[str], bool] | None = None, max_len: int = 64, style: str = UPPER_HYPHEN) -> str:
    """Mint a code from a name for entries created without one (W-SYS-012).

    `code` is a required column on every reference entry, but the UI's inline add
    form and the import template both let an admin supply only a name — so one is
    derived here rather than rejected. Geo nodes pass the parent's code as
    `prefix`, which makes the result globally unique (the DHIS2 middleware keys
    org units on these codes) and visibly locally-minted, so it can never be
    mistaken for a code from the vendored openadmindata dataset.

    `style` picks the house convention of the registry being written —
    `UPPER_HYPHEN` for geo and the flat registries, `LOWER_SNAKE` for option items.
    It defaults to `UPPER_HYPHEN` so the callers that key external crosswalks keep
    minting exactly what they always have, including the 0003 backfill migration
    whose output is already in every deployed database.

    `taken(candidate) -> bool` resolves collisions by appending 2, 3, … after the
    style's separator, while staying inside `max_len`.
    """
    # `slugify` ASCII-folds, and an en/em dash folds to *nothing* rather than to a
    # hyphen — so an admin typing the age band "0–5 years" (the dash a word
    # processor or phone keyboard inserts) got the code "05-YEARS" while "0-5 years"
    # got "0-5-YEARS". Codes are permanent and the DHIS2 middleware keys org units
    # on them, so the two spellings must not diverge on an invisible character.
    slug = slugify(_ASCII_DASHES.sub("-", name or ""))
    if style == LOWER_SNAKE:
        sep, slug, fallback = "_", slug.replace("-", "_"), "item"
    else:
        sep, slug, fallback = "-", slug.upper(), "ITEM"
    base = f"{prefix.strip(sep)}{sep}{slug}" if prefix else slug
    base = base[:max_len].strip(sep) or fallback
    if taken is None:
        return base
    candidate, n = base, 1
    while taken(candidate):
        n += 1
        suffix = f"{sep}{n}"
        candidate = f"{base[: max_len - len(suffix)].strip(sep)}{suffix}"
    return candidate


def _int_cell(value, label: str = "sort_order") -> int:
    """A spreadsheet cell as a whole number; raises ValueError with a row-ready message."""
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        raise ValueError(f"{label}='{value}' must be a whole number.") from None


def _fits(model, row: dict) -> str | None:
    """Which supplied value overflows its column, if any.

    Bulk imports write with `objects.create()` and so skip `full_clean()` — without
    this a 201-character name is a database `DataError` and an HTTP 500 rather than a
    row in the error report.
    """
    for field, value in row.items():
        try:
            limit = model._meta.get_field(field).max_length
        except Exception:  # noqa: BLE001 — non-model keys (parent instances) simply have no limit
            continue
        if limit and isinstance(value, str) and len(value) > limit:
            return f"{field} is longer than {limit} characters."
    return None


CONTENT_TYPE_XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _authenticated(user: Any) -> bool:
    return user is not None and getattr(user, "is_authenticated", False) and getattr(user, "is_active", False)


def _require_manage(requester: Any) -> dict:
    return authorize(requester, Permission.MANAGE_REFERENCE_DATA)


def _ser(obj: Any) -> dict:
    from . import serializers as S

    mapping = {
        Country: S.CountrySerializer,
        State: S.StateSerializer,
        LGA: S.LGASerializer,
        Ward: S.WardSerializer,
        Settlement: S.SettlementSerializer,
        RegulatoryAuthority: S.RegulatoryAuthoritySerializer,
        ExternalOrganization: S.ExternalOrganizationSerializer,
        HealthFacility: S.HealthFacilitySerializer,
        OptionItem: S.OptionItemSerializer,
    }
    return mapping[type(obj)](obj).data


def _audit(requester, verb, obj, ip=None, payload=None, extra=None):
    AuditService.record(
        actor=requester,
        verb=verb,
        entity_type=f"refdata.{type(obj).__name__}",
        entity_id=getattr(obj, "id", ""),
        payload=payload,
        ip=ip,
        metadata=extra or {},
    )


# --------------------------------------------------------------------------- #
# Generic guarded operations (any ReferenceEntry or OptionItem)
# --------------------------------------------------------------------------- #
def _deactivate(requester, obj, ip=None) -> dict:
    if obj.is_system:
        return {"success": False, "message": "System entries cannot be deactivated.", "error_code": "FORBIDDEN"}
    obj.active = False
    obj.save(update_fields=["active", "updated_at"])
    _audit(requester, AuditVerb.UPDATE, obj, ip=ip, extra={"action": "deactivate"})
    return {"success": True, "message": "Entry deactivated.", "data": _ser(obj)}


def _activate(requester, obj, ip=None) -> dict:
    obj.active = True
    obj.save(update_fields=["active", "updated_at"])
    _audit(requester, AuditVerb.UPDATE, obj, ip=ip, extra={"action": "activate"})
    return {"success": True, "message": "Entry activated.", "data": _ser(obj)}


def _delete(requester, obj, ip=None) -> dict:
    if obj.is_system:
        return {"success": False, "message": "System entries cannot be deleted.", "error_code": "FORBIDDEN"}
    if reference_count(obj, deep=True) > 0:
        return dict(_IN_USE)
    entity_type, entity_id = f"refdata.{type(obj).__name__}", obj.id
    try:
        with transaction.atomic():
            obj.delete()
            _record_deletion(obj, entity_id)
    except (ProtectedError, IntegrityError):
        # The database is the backstop for a reference no checker knows about yet.
        return dict(_IN_USE)
    AuditService.record(actor=requester, verb=AuditVerb.DELETE, entity_type=entity_type, entity_id=entity_id, ip=ip)
    return {"success": True, "message": "Entry deleted.", "data": None}


_CODE_IMMUTABLE = {"success": False, "message": "A code cannot be changed once created.", "error_code": "VALIDATION_ERROR"}


def _code_changed(obj, data: dict) -> bool:
    """A code is the key devices, imports and the DHIS2 middleware match on (W-SYS-012)."""
    code = (data.get("code") or "").strip()
    return bool(code) and code != obj.code


_IN_USE = {"success": False, "message": "This entry is in use; deactivate it instead of deleting.", "error_code": "VALIDATION_ERROR"}


def _record_deletion(obj, entity_id) -> None:
    kind = _SYNC_KINDS.get(type(obj).__name__)
    if kind:
        ReferenceDeletion.objects.create(kind=kind, entity_id=entity_id)


def _reorder(requester, model, ids: list, ip=None) -> dict:
    objs = {str(o.id): o for o in model.objects.filter(id__in=ids)}
    for index, oid in enumerate(ids):
        obj = objs.get(str(oid))
        if obj and obj.sort_order != index:
            obj.sort_order = index
            obj.save(update_fields=["sort_order", "updated_at"])
    AuditService.record(actor=requester, verb=AuditVerb.UPDATE, entity_type=f"refdata.{model.__name__}", entity_id="", ip=ip, metadata={"action": "reorder", "ids": [str(i) for i in ids]})
    return {"success": True, "message": "Order updated.", "data": None}


# --------------------------------------------------------------------------- #
# Geo hierarchy
# --------------------------------------------------------------------------- #
def states_by_ids(ids) -> list[dict]:
    """Resolve state ids to `{id, code, name}` dicts, unscoped and ungated.

    `projects` needs this to validate the states a programme declares it covers
    (W-SYS-023). It cannot reach `refdata.models` — that import is forbidden —
    and it must not be geo-scoped either: an administrator setting a project's
    footprint is describing the programme, not reading data through their own
    slice of the map. Dicts rather than model instances, so the boundary holds.
    """
    wanted = list(dict.fromkeys(ids or []))
    if not wanted:
        return []
    return [{"id": str(s.id), "code": s.code, "name": s.name_en} for s in State.objects.filter(id__in=wanted).order_by("name_en")]


def ward_index(state_ids) -> list[dict]:
    """Every active ward under these states, with its LGA and state, as flat dicts.

    The community importer (phase 52) needs to turn the names a programme officer types
    — "Kano / Gwarzo / Getso" — into ward, LGA and state ids, and to offer the same
    list as a dropdown in its template. Unscoped and ungated, like `states_by_ids`:
    the caller has already been authorized and restricts the states to its project's.
    """
    wanted = list(dict.fromkeys(str(i) for i in (state_ids or []) if i))
    if not wanted:
        return []
    qs = Ward.objects.filter(lga__state_id__in=wanted, active=True, lga__active=True).select_related("lga", "lga__state").order_by("lga__state__name_en", "lga__name_en", "name_en")
    return [
        {
            "ward_id": str(w.id),
            "ward": w.name_en,
            "ward_code": w.code,
            "lga_id": str(w.lga_id),
            "lga": w.lga.name_en,
            "lga_code": w.lga.code,
            "state_id": str(w.lga.state_id),
            "state": w.lga.state.name_en,
            "state_code": w.lga.state.code,
        }
        for w in qs
    ]


#: `reference` entity name (rendering contract §5) -> the model that owns it.
#: Only the entities refdata itself owns; the ones living in higher modules
#: register a resolver with forms_engine instead (it cannot import them).
_ENTITY_MODELS = {
    "state": State,
    "lga": LGA,
    "ward": Ward,
    "settlement": Settlement,
    "organization": ExternalOrganization,
    "health_facility": HealthFacility,
}


def names_by_ids(entity: str, ids) -> dict:
    """Resolve reference-entity ids to display names, unscoped and ungated.

    `forms_engine.display` needs this to turn the UUIDs a submission stores for
    its `reference` fields into something a reviewer can read. Unscoped for the
    same reason `states_by_ids` is: the caller has already been authorized and
    scope-filtered on the *record*, so naming what that record points at reveals
    nothing the record did not already carry. An unknown entity resolves to
    nothing rather than raising — the display seam degrades to raw ids.

    Returns {str(id): name}; `name_ha` is deliberately not returned, because
    every label on this path is English today (rendering contract §8) and a
    bilingual shape here would have to be threaded through the whole tree for a
    translation that does not exist yet.
    """
    model = _ENTITY_MODELS.get(entity)
    wanted = list(dict.fromkeys(str(i) for i in (ids or []) if i))
    if model is None or not wanted:
        return {}
    return {str(row.id): row.name_en for row in model.objects.filter(id__in=wanted).only("id", "name_en")}


def option_labels(list_codes) -> dict:
    """{list code: {item code: label}} for the named option lists — one query.

    The read-path companion to `option_item_codes`, which returns codes only. A
    submission stores `OptionItem.code` (W-SYS-013), so every screen that shows
    a captured answer to a human needs this map. Inactive items are included on
    purpose: an answer captured against an option that has since been retired
    must still render as the label the capturer saw, not as a bare code.
    """
    codes = list(dict.fromkeys(c for c in (list_codes or []) if c))
    if not codes:
        return {}
    labels: dict[str, dict[str, str]] = {code: {} for code in codes}
    for item in OptionItem.objects.filter(option_list__code__in=codes).select_related("option_list").only("code", "label_en", "option_list__code"):
        labels[item.option_list.code][item.code] = item.label_en
    return labels


def option_code_order(list_code: str) -> list:
    """A list's **active** item codes in the admin's order.

    For a surface that presents one column, chip or bucket per code and therefore needs
    an order rather than a set — the status roll-ups. Active only, because a retired
    option should not claim a permanent chip reading 0; a retired code still held by a
    row is added back by the caller, which is the only reason it should still appear.
    """
    return list(
        OptionItem.objects.filter(option_list__code=list_code, active=True).order_by("sort_order", "code").values_list("code", flat=True)
    )


def code_tally(values, list_code: str, order=None) -> dict:
    """Count coded values, seeded with the list's active codes in the admin's order.

    The counting half of `option_code_order`, because every status roll-up in this
    codebase had independently written the same three lines and the same bug with them:
    a fixed `{a: 0, b: 0, c: 0}` and `if value in counts`, which **accepts a code at the
    write door and then drops it from the display**. The chips then add up to fewer rows
    than the document holds, and nothing says so.

    A code held by a row but no longer offered is counted and appended — a retired option
    must still be totalled or the numbers lie; it simply earns no permanent zero bucket.
    Blank is skipped: an unanswered row is not a bucket.

    `order` is accepted so a caller looping over many documents reads the vocabulary
    once rather than once per document.
    """
    if order is None:
        order = option_code_order(list_code)
    counts = {code: 0 for code in order}
    for value in values:
        if not value:
            continue
        counts[value] = counts.get(value, 0) + 1
    return counts


def option_lists_detail(list_codes) -> dict:
    """`{list code: {name, items: [{code, label, active, sort_order}]}}` — one query.

    `option_labels` with what an external catalogue needs and a label map drops: the
    list's name, the admin's order and whether an item is still offered. The DHIS2
    middleware maps every code a value can carry (phase 60), so **inactive items are
    included and flagged** — a retired option still turns up in an old month. A code
    with no list on this instance is simply absent.
    """
    codes = list(dict.fromkeys(c for c in (list_codes or []) if c))
    if not codes:
        return {}
    out: dict = {}
    for option_list in OptionList.objects.filter(code__in=codes).prefetch_related("items").order_by("code"):
        items = sorted(option_list.items.all(), key=lambda i: (i.sort_order, i.code))
        out[option_list.code] = {
            "name": option_list.name,
            "items": [{"code": i.code, "label": i.label_en, "active": i.active, "sort_order": i.sort_order} for i in items],
        }
    return out


def lga_index() -> dict:
    """Every active state and LGA as codes and names — `{"states": [...], "lgas": [...]}`.

    The org-unit half of the indicator metadata (phase 60): the codes a snapshot keys
    its values on, so the middleware can build its crosswalk to DHIS2 org units before
    the first value arrives. Unscoped and ungated like `ward_index` — geography is
    reference data, and the caller has already been authorized.
    """
    states = [{"code": s.code, "name": s.name_en} for s in State.objects.filter(active=True).order_by("name_en")]
    lgas = [
        {"code": lga.code, "name": lga.name_en, "state_code": lga.state.code}
        for lga in LGA.objects.filter(active=True, state__active=True).select_related("state").order_by("state__name_en", "name_en")
    ]
    return {"states": states, "lgas": lgas}


def normalized_settlement_name(name) -> str:
    """Lower-case, trimmed, inner whitespace collapsed — the same rule
    `projects.Community` enforces for its one-settlement-per-ward constraint, so two
    spellings the platform treats as one community are one place here too."""
    return re.sub(r"\s+", " ", str(name or "")).strip().lower()


def settlement_codes_by_name(ward_codes) -> dict:
    """`{(ward code, normalized name): settlement code}` for the active registry
    settlements under these wards — one query. Lets a typed settlement name (a DIP
    day, a community with no registry link) resolve to the registry's permanent code
    when the registry has that settlement (phase 61)."""
    wanted = [c for c in dict.fromkeys(ward_codes or []) if c]
    if not wanted:
        return {}
    qs = Settlement.objects.filter(ward__code__in=wanted, active=True).values("code", "name_en", "ward__code")
    return {(s["ward__code"], normalized_settlement_name(s["name_en"])): s["code"] for s in qs}


def ward_index_codes() -> list[dict]:
    """Every active ward as `{code, name, lga_code}` — the ward level of the indicator
    metadata's org units (phase 61). Unscoped like `lga_index`: geography is
    reference data. (Settlements are not listed in full: the MLoS alone is ~300k.)"""
    return [
        {"code": w["code"], "name": w["name_en"], "lga_code": w["lga__code"]}
        for w in Ward.objects.filter(active=True, lga__active=True).values("code", "name_en", "lga__code").order_by("lga__code", "name_en")
    ]


def active_state_ids() -> list:
    """Every active state — the migration's fallback for a project with no communities."""
    return list(State.objects.filter(active=True).values_list("id", flat=True))


class GeoService:
    @staticmethod
    def list_states(requester) -> dict:
        if not _authenticated(requester):
            return {"success": False, "message": "Authentication required.", "error_code": "UNAUTHORIZED"}
        qs = scope_queryset(requester, State.objects.all(), state_field="id")
        return {"success": True, "message": "States retrieved.", "data": [_ser(s) for s in qs]}

    @staticmethod
    def list_lgas(requester, state_id) -> dict:
        if not _authenticated(requester):
            return {"success": False, "message": "Authentication required.", "error_code": "UNAUTHORIZED"}
        qs = scope_queryset(requester, LGA.objects.filter(state_id=state_id), state_field="state_id")
        return {"success": True, "message": "LGAs retrieved.", "data": [_ser(x) for x in qs]}

    @staticmethod
    def list_wards(requester, lga_id) -> dict:
        if not _authenticated(requester):
            return {"success": False, "message": "Authentication required.", "error_code": "UNAUTHORIZED"}
        qs = scope_queryset(requester, Ward.objects.filter(lga_id=lga_id), state_field="lga__state_id", lga_field="lga_id")
        return {"success": True, "message": "Wards retrieved.", "data": [_ser(x) for x in qs]}

    @staticmethod
    def list_settlements(requester, ward_id) -> dict:
        if not _authenticated(requester):
            return {"success": False, "message": "Authentication required.", "error_code": "UNAUTHORIZED"}
        qs = Settlement.objects.filter(ward_id=ward_id)
        return {"success": True, "message": "Settlements retrieved.", "data": [_ser(x) for x in qs]}

    @staticmethod
    def _create_child(requester, model, parent_field, parent_model, parent_id, data, ip) -> dict:
        auth = _require_manage(requester)
        if not auth["success"]:
            return auth
        parent = parent_model.objects.filter(id=parent_id).first()
        if not parent:
            return {"success": False, "message": f"{parent_model.__name__} not found.", "error_code": "NOT_FOUND"}
        name_en = data["name_en"]
        # The inline add form sends a name only; `code` is required on the model,
        # so derive one from the name under this parent (W-SYS-012).
        code = (data.get("code") or "").strip() or derive_code(
            name_en,
            prefix=parent.code,
            taken=lambda c: model.objects.filter(code=c, **{parent_field: parent}).exists(),
        )
        obj = model(
            name_en=name_en,
            name_ha=data.get("name_ha", ""),
            sort_order=data.get("sort_order", 0),
            code=code,
            created_by=requester if getattr(requester, "pk", None) else None,
            **{parent_field: parent},
        )
        try:
            obj.full_clean(exclude=["created_by"])
            obj.save()
        except Exception as exc:  # noqa: BLE001 — surface model validation as a service error
            return {"success": False, "message": "; ".join(getattr(exc, "messages", [str(exc)])), "error_code": "VALIDATION_ERROR"}
        _audit(requester, AuditVerb.CREATE, obj, ip=ip, payload=data)
        return {"success": True, "message": f"{model.__name__} created.", "http_status": 201, "data": _ser(obj)}

    @staticmethod
    def create_lga(requester, state_id, data, ip=None) -> dict:
        return GeoService._create_child(requester, LGA, "state", State, state_id, data, ip)

    @staticmethod
    def create_ward(requester, lga_id, data, ip=None) -> dict:
        return GeoService._create_child(requester, Ward, "lga", LGA, lga_id, data, ip)

    @staticmethod
    def create_settlement(requester, ward_id, data, ip=None) -> dict:
        return GeoService._create_child(requester, Settlement, "ward", Ward, ward_id, data, ip)

    @staticmethod
    def update_node(requester, model, node_id, data, ip=None) -> dict:
        auth = _require_manage(requester)
        if not auth["success"]:
            return auth
        obj = model.objects.filter(id=node_id).first()
        if not obj:
            return {"success": False, "message": f"{model.__name__} not found.", "error_code": "NOT_FOUND"}
        if _code_changed(obj, data):
            return dict(_CODE_IMMUTABLE)
        for field in ("name_en", "name_ha", "sort_order"):
            if field in data:
                setattr(obj, field, data[field])
        obj.save()
        _audit(requester, AuditVerb.UPDATE, obj, ip=ip, payload=data)
        return {"success": True, "message": f"{model.__name__} updated.", "data": _ser(obj)}

    @staticmethod
    def set_active(requester, model, node_id, active: bool, ip=None) -> dict:
        auth = _require_manage(requester)
        if not auth["success"]:
            return auth
        obj = model.objects.filter(id=node_id).first()
        if not obj:
            return {"success": False, "message": f"{model.__name__} not found.", "error_code": "NOT_FOUND"}
        return _activate(requester, obj, ip) if active else _deactivate(requester, obj, ip)

    @staticmethod
    def delete_node(requester, model, node_id, ip=None) -> dict:
        auth = _require_manage(requester)
        if not auth["success"]:
            return auth
        obj = model.objects.filter(id=node_id).first()
        if not obj:
            return {"success": False, "message": f"{model.__name__} not found.", "error_code": "NOT_FOUND"}
        return _delete(requester, obj, ip)


# --------------------------------------------------------------------------- #
# Spreadsheet import for the ward / settlement tail of the geo hierarchy (W-SYS-011)
# --------------------------------------------------------------------------- #
class GeoImportService:
    TARGETS = {
        "ward": {"model": Ward, "parent_model": LGA, "parent_field": "lga", "parent_code_col": "lga_code"},
        "settlement": {"model": Settlement, "parent_model": Ward, "parent_field": "ward", "parent_code_col": "ward_code"},
    }

    @staticmethod
    def build_template(requester, target: str, parent_id=None) -> dict:
        """The fill-in-me workbook for `target`, with valid parent codes on a second sheet.

        `parent_id` narrows that sheet to what the admin is looking at — a State for
        wards, an LGA for settlements — so they get their own LGAs rather than all 774.
        Gated on `manage_reference_data`: the template exists only to be imported.
        """
        auth = _require_manage(requester)
        if not auth["success"]:
            return auth
        if target not in GeoImportService.TARGETS:
            return {"success": False, "message": "Unknown import target.", "error_code": "NOT_FOUND"}
        if parent_id:
            try:
                parent_id = UUID(str(parent_id))
            except ValueError:
                return {"success": False, "message": "parent must be a UUID.", "error_code": "VALIDATION_ERROR"}

        if target == "ward":
            qs = LGA.objects.filter(active=True).select_related("state")
            if parent_id:
                qs = qs.filter(state_id=parent_id)
            parents = [{"code": o.code, "name": o.name_en, "parent": o.state.name_en} for o in qs.order_by("state__name_en", "name_en")]
        else:
            qs = Ward.objects.filter(active=True).select_related("lga")
            if parent_id:
                qs = qs.filter(lga_id=parent_id)
            parents = [{"code": o.code, "name": o.name_en, "parent": o.lga.name_en} for o in qs.order_by("lga__name_en", "name_en")]

        from .import_template import build_import_template

        return {
            "success": True,
            "message": "Template generated.",
            "data": {
                "bytes": build_import_template(target, parents),
                "content_type": CONTENT_TYPE_XLSX,
                "filename": f"{target}-import-template.xlsx",
            },
        }

    @staticmethod
    def import_rows(requester, target: str, rows: list[dict], commit: bool, ip=None, source: dict | None = None) -> dict:
        auth = _require_manage(requester)
        if not auth["success"]:
            return auth
        spec = GeoImportService.TARGETS.get(target)
        if not spec:
            return {"success": False, "message": "Unknown import target.", "error_code": "VALIDATION_ERROR"}

        model, parent_model = spec["model"], spec["parent_model"]
        parent_field, parent_code_col = spec["parent_field"], spec["parent_code_col"]
        parents = {p.code: p for p in parent_model.objects.all()}
        seen: set = set()
        errors: list[dict] = []
        planned: list[dict] = []

        for i, row in enumerate(rows, start=1):
            parent_code = (row.get(parent_code_col) or "").strip()
            code = (row.get("code") or "").strip()
            name_en = (row.get("name_en") or "").strip()
            if not name_en:
                errors.append({"row": i, "error": "name_en is required."})
                continue
            parent = parents.get(parent_code)
            if not parent:
                errors.append({"row": i, "error": f"{parent_code_col}='{parent_code}' not found."})
                continue
            try:
                sort_order = _int_cell(row.get("sort_order"))
            except ValueError as exc:
                errors.append({"row": i, "error": str(exc)})
                continue
            # A code the admin actually typed stays their code — a duplicate is a row
            # error, never silently renamed. Only a blank cell is derived (W-SYS-012).
            if code:
                if (parent.id, code) in seen or model.objects.filter(**{parent_field: parent}, code=code).exists():
                    errors.append({"row": i, "error": f"Duplicate code '{code}' under {parent_code}."})
                    continue
            else:
                code = derive_code(
                    name_en,
                    prefix=parent.code,
                    taken=lambda c, p=parent: (p.id, c) in seen or model.objects.filter(code=c, **{parent_field: p}).exists(),
                )
            plan = {parent_field: parent, "code": code, "name_en": name_en, "name_ha": (row.get("name_ha") or "").strip(), "sort_order": sort_order}
            overflow = _fits(model, plan)
            if overflow:
                errors.append({"row": i, "error": overflow})
                continue
            seen.add((parent.id, code))
            planned.append(plan)

        report = {"target": target, "total": len(rows), "valid": len(planned), "error_count": len(errors), "errors": errors[:200], "committed": False}

        # Dry-run, or a commit that has any error → write nothing (all-or-nothing).
        if not commit or errors:
            message = "Validation report (nothing written)." if not commit else "Import blocked by errors (nothing written)."
            return {"success": True, "message": message, "data": report}

        with transaction.atomic():
            for plan in planned:
                model.objects.create(created_by=requester if getattr(requester, "pk", None) else None, **plan)
        report["committed"] = True
        report["created"] = len(planned)
        # File provenance (name + sha256) is part of the import's audit trail (FR-W-011).
        AuditService.record(
            actor=requester,
            verb=AuditVerb.CREATE,
            entity_type=f"refdata.{model.__name__}",
            ip=ip,
            metadata={"import": target, "created": len(planned), **(source or {})},
        )
        return {"success": True, "message": f"Imported {len(planned)} {target}(s).", "data": report}


# --------------------------------------------------------------------------- #
# Flat registries (Regulatory Authority / External Organization / Health Facility)
# --------------------------------------------------------------------------- #
def _is_uuid(value) -> bool:
    try:
        UUID(str(value))
    except ValueError:
        return False
    return True


def _set_facility_lga(obj, data: dict) -> Optional[dict]:
    """Apply `lga_id` to a health facility (blank clears it); an error dict on a bad id."""
    if not isinstance(obj, HealthFacility) or "lga_id" not in data:
        return None
    lga_id = data["lga_id"] or None
    if lga_id and not (_is_uuid(lga_id) and LGA.objects.filter(id=lga_id).exists()):
        return {"success": False, "message": "LGA not found.", "error_code": "VALIDATION_ERROR"}
    obj.lga_id = lga_id
    return None


class RegistryService:
    MODELS = {
        "regulatory-authorities": RegulatoryAuthority,
        "organizations": ExternalOrganization,
        "health-facilities": HealthFacility,
    }

    @staticmethod
    def _model(kind: str):
        return RegistryService.MODELS.get(kind)

    @staticmethod
    def list_entries(requester, kind, filters: Optional[dict] = None) -> dict:
        if not _authenticated(requester):
            return {"success": False, "message": "Authentication required.", "error_code": "UNAUTHORIZED"}
        model = RegistryService._model(kind)
        if not model:
            return {"success": False, "message": "Unknown registry.", "error_code": "NOT_FOUND"}
        qs = model.objects.select_related("lga") if model is HealthFacility else model.objects.all()
        filters = filters or {}
        if filters.get("search"):
            from common.search import search_q

            fields = ["code", "name_en", "name_ha"] + [f for f in ("acronym", "facility_type") if hasattr(model, f)]
            qs = qs.filter(search_q(filters["search"], fields))
        if filters.get("status") in ("active", "inactive"):
            qs = qs.filter(active=filters["status"] == "active")
        return {"success": True, "message": "Entries retrieved.", "data": [_ser(o) for o in qs]}

    @staticmethod
    def create_entry(requester, kind, data, ip=None) -> dict:
        auth = _require_manage(requester)
        if not auth["success"]:
            return auth
        model = RegistryService._model(kind)
        if not model:
            return {"success": False, "message": "Unknown registry.", "error_code": "NOT_FOUND"}
        obj = model(
            # Registries have no parent to prefix with, so the slug stands alone.
            code=(data.get("code") or "").strip() or derive_code(data["name_en"], taken=lambda c: model.objects.filter(code=c).exists()),
            name_en=data["name_en"],
            name_ha=data.get("name_ha", ""),
            sort_order=data.get("sort_order", 0),
            created_by=requester if getattr(requester, "pk", None) else None,
        )
        for field in ("acronym", "facility_type"):
            if field in data and hasattr(obj, field):
                setattr(obj, field, data[field])
        bad = _set_facility_lga(obj, data)
        if bad:
            return bad
        obj.save()
        _audit(requester, AuditVerb.CREATE, obj, ip=ip, payload=data)
        return {"success": True, "message": "Entry created.", "http_status": 201, "data": _ser(obj)}

    @staticmethod
    def update_entry(requester, kind, entry_id, data, ip=None) -> dict:
        auth = _require_manage(requester)
        if not auth["success"]:
            return auth
        model = RegistryService._model(kind)
        if not model:
            return {"success": False, "message": "Unknown registry.", "error_code": "NOT_FOUND"}
        obj = model.objects.filter(id=entry_id).first()
        if not obj:
            return {"success": False, "message": "Entry not found.", "error_code": "NOT_FOUND"}
        if _code_changed(obj, data):
            return dict(_CODE_IMMUTABLE)
        for field in ("name_en", "name_ha", "sort_order", "acronym", "facility_type"):
            if field in data and hasattr(obj, field):
                setattr(obj, field, data[field])
        bad = _set_facility_lga(obj, data)
        if bad:
            return bad
        obj.save()
        _audit(requester, AuditVerb.UPDATE, obj, ip=ip, payload=data)
        return {"success": True, "message": "Entry updated.", "data": _ser(obj)}

    @staticmethod
    def set_active(requester, kind, entry_id, active: bool, ip=None) -> dict:
        auth = _require_manage(requester)
        if not auth["success"]:
            return auth
        model = RegistryService._model(kind)
        obj = model.objects.filter(id=entry_id).first() if model else None
        if not obj:
            return {"success": False, "message": "Entry not found.", "error_code": "NOT_FOUND"}
        return _activate(requester, obj, ip) if active else _deactivate(requester, obj, ip)

    @staticmethod
    def delete_entry(requester, kind, entry_id, ip=None) -> dict:
        auth = _require_manage(requester)
        if not auth["success"]:
            return auth
        model = RegistryService._model(kind)
        obj = model.objects.filter(id=entry_id).first() if model else None
        if not obj:
            return {"success": False, "message": "Entry not found.", "error_code": "NOT_FOUND"}
        return _delete(requester, obj, ip)


# --------------------------------------------------------------------------- #
# Spreadsheet import for the flat registries (W-SYS-010)
#
# The geo twin above is keyed on a parent's code, one hierarchy level at a time.
# Registries are flat, so `code` is unique registry-wide rather than per-parent, and
# each kind carries its own attribute columns. A health facility's LGA is the one
# cross-reference: optional, and resolved by code like geo's parents.
# --------------------------------------------------------------------------- #
class RegistryImportService:
    @staticmethod
    def build_template(requester, kind: str, parent_id=None) -> dict:
        """The fill-in-me workbook for `kind`.

        Health facilities get a second sheet of valid `lga_code`s driving a dropdown;
        `parent_id` (a State) narrows it. The other registries need no reference sheet.
        """
        auth = _require_manage(requester)
        if not auth["success"]:
            return auth
        if kind not in RegistryService.MODELS:
            return {"success": False, "message": "Unknown registry.", "error_code": "NOT_FOUND"}
        if parent_id:
            try:
                parent_id = UUID(str(parent_id))
            except ValueError:
                return {"success": False, "message": "parent must be a UUID.", "error_code": "VALIDATION_ERROR"}

        lgas = None
        if kind == "health-facilities":
            qs = LGA.objects.filter(active=True).select_related("state")
            if parent_id:
                qs = qs.filter(state_id=parent_id)
            lgas = [{"code": o.code, "name": o.name_en, "parent": o.state.name_en} for o in qs.order_by("state__name_en", "name_en")]

        from .import_template import build_registry_template

        return {
            "success": True,
            "message": "Template generated.",
            "data": {
                "bytes": build_registry_template(kind, lgas),
                "content_type": CONTENT_TYPE_XLSX,
                "filename": f"{kind}-import-template.xlsx",
            },
        }

    @staticmethod
    def import_rows(requester, kind: str, rows: list[dict], commit: bool, ip=None, source: dict | None = None) -> dict:
        auth = _require_manage(requester)
        if not auth["success"]:
            return auth
        model = RegistryService.MODELS.get(kind)
        if not model:
            return {"success": False, "message": "Unknown registry.", "error_code": "NOT_FOUND"}

        from .import_template import registry_columns

        extras = [c for c in registry_columns(kind) if c not in ("code", "name_en", "name_ha", "sort_order", "lga_code")]
        wants_lga = "lga_code" in registry_columns(kind)
        lgas = {o.code: o for o in LGA.objects.all()} if wants_lga else {}

        seen: set = set()
        errors: list[dict] = []
        planned: list[dict] = []

        for i, row in enumerate(rows, start=1):
            code = (row.get("code") or "").strip()
            name_en = (row.get("name_en") or "").strip()
            if not name_en:
                errors.append({"row": i, "error": "name_en is required."})
                continue
            try:
                sort_order = _int_cell(row.get("sort_order"))
            except ValueError as exc:
                errors.append({"row": i, "error": str(exc)})
                continue

            plan = {"name_en": name_en, "name_ha": (row.get("name_ha") or "").strip(), "sort_order": sort_order}
            for field in extras:
                plan[field] = (row.get(field) or "").strip()

            if wants_lga:
                lga_code = (row.get("lga_code") or "").strip()
                if lga_code:
                    # Optional column: blank leaves the facility unassigned, but a code
                    # that resolves to nothing is a mistake worth reporting.
                    if lga_code not in lgas:
                        errors.append({"row": i, "error": f"lga_code='{lga_code}' not found."})
                        continue
                    plan["lga"] = lgas[lga_code]

            # A code the admin typed stays theirs — a duplicate is a row error, never
            # silently renamed. Only a blank cell is derived (W-SYS-012).
            if code:
                if code in seen or model.objects.filter(code=code).exists():
                    errors.append({"row": i, "error": f"Duplicate code '{code}'."})
                    continue
            else:
                code = derive_code(name_en, taken=lambda c: c in seen or model.objects.filter(code=c).exists())
            plan["code"] = code

            overflow = _fits(model, plan)
            if overflow:
                errors.append({"row": i, "error": overflow})
                continue
            seen.add(code)
            planned.append(plan)

        report = {"target": kind, "total": len(rows), "valid": len(planned), "error_count": len(errors), "errors": errors[:200], "committed": False}

        # Dry-run, or a commit that has any error → write nothing (all-or-nothing).
        if not commit or errors:
            message = "Validation report (nothing written)." if not commit else "Import blocked by errors (nothing written)."
            return {"success": True, "message": message, "data": report}

        with transaction.atomic():
            for plan in planned:
                model.objects.create(created_by=requester if getattr(requester, "pk", None) else None, **plan)
        report["committed"] = True
        report["created"] = len(planned)
        AuditService.record(
            actor=requester,
            verb=AuditVerb.CREATE,
            entity_type=f"refdata.{model.__name__}",
            ip=ip,
            metadata={"import": kind, "created": len(planned), **(source or {})},
        )
        return {"success": True, "message": f"Imported {len(planned)} entr{'y' if len(planned) == 1 else 'ies'}.", "data": report}


# --------------------------------------------------------------------------- #
# Option lists (W-SYS-013)
# --------------------------------------------------------------------------- #
class OptionListService:
    @staticmethod
    def list_lists(requester) -> dict:
        if not _authenticated(requester):
            return {"success": False, "message": "Authentication required.", "error_code": "UNAUTHORIZED"}
        from .serializers import OptionListSerializer

        return {"success": True, "message": "Option lists retrieved.", "data": [OptionListSerializer(ol).data for ol in OptionList.objects.all()]}

    @staticmethod
    def get_list(requester, list_id) -> dict:
        if not _authenticated(requester):
            return {"success": False, "message": "Authentication required.", "error_code": "UNAUTHORIZED"}
        from .serializers import OptionListSerializer

        ol = OptionList.objects.filter(id=list_id).first()
        if not ol:
            return {"success": False, "message": "Option list not found.", "error_code": "NOT_FOUND"}
        return {"success": True, "message": "Option list retrieved.", "data": OptionListSerializer(ol).data}

    @staticmethod
    def create_list(requester, data, ip=None) -> dict:
        auth = _require_manage(requester)
        if not auth["success"]:
            return auth
        if OptionList.objects.filter(code=data["code"]).exists():
            return {"success": False, "message": "An option list with that code already exists.", "error_code": "VALIDATION_ERROR"}
        from .serializers import OptionListSerializer

        ol = OptionList.objects.create(
            code=data["code"],
            name=data["name"],
            description=data.get("description", ""),
            allows_other_text=data.get("allows_other_text", False),
            created_by=requester if getattr(requester, "pk", None) else None,
        )
        _audit(requester, AuditVerb.CREATE, ol, ip=ip, payload=data)
        return {"success": True, "message": "Option list created.", "http_status": 201, "data": OptionListSerializer(ol).data}

    @staticmethod
    def update_list(requester, list_id, data, ip=None) -> dict:
        auth = _require_manage(requester)
        if not auth["success"]:
            return auth
        ol = OptionList.objects.filter(id=list_id).first()
        if not ol:
            return {"success": False, "message": "Option list not found.", "error_code": "NOT_FOUND"}
        # Code is immutable; name/description/allows_other_text are editable.
        for field in ("name", "description", "allows_other_text"):
            if field in data:
                setattr(ol, field, data[field])
        ol.save()
        _audit(requester, AuditVerb.UPDATE, ol, ip=ip, payload=data)
        from .serializers import OptionListSerializer

        return {"success": True, "message": "Option list updated.", "data": OptionListSerializer(ol).data}

    @staticmethod
    def delete_list(requester, list_id, ip=None) -> dict:
        auth = _require_manage(requester)
        if not auth["success"]:
            return auth
        ol = OptionList.objects.filter(id=list_id).first()
        if not ol:
            return {"success": False, "message": "Option list not found.", "error_code": "NOT_FOUND"}
        if ol.is_system:
            return {"success": False, "message": "System option lists cannot be deleted.", "error_code": "FORBIDDEN"}
        # A bound list is part of a published form's contract: its codes are what
        # `FormsEngineService.validate` checks answers against, so removing it would
        # leave that field unvalidatable. `forms_engine` answers this through the
        # reference-checker seam — refdata cannot see documents.
        bound_documents = reference_count(ol, deep=True)
        if bound_documents:
            return {
                "success": False,
                "message": f"{bound_documents} published form{'s' if bound_documents != 1 else ''} use this list — retire its items instead of deleting it.",
                "error_code": "VALIDATION_ERROR",
            }
        if any(reference_count(item, deep=True) > 0 for item in ol.items.all()):
            return {"success": False, "message": "This list has referenced items; deactivate them instead.", "error_code": "VALIDATION_ERROR"}
        list_id_val = ol.id
        with transaction.atomic():
            ol.delete()
            _record_deletion(ol, list_id_val)
        AuditService.record(actor=requester, verb=AuditVerb.DELETE, entity_type="refdata.OptionList", entity_id=list_id_val, ip=ip)
        return {"success": True, "message": "Option list deleted.", "data": None}

    # -- items -------------------------------------------------------------- #
    @staticmethod
    def add_item(requester, list_id, data, ip=None) -> dict:
        auth = _require_manage(requester)
        if not auth["success"]:
            return auth
        ol = OptionList.objects.filter(id=list_id).first()
        if not ol:
            return {"success": False, "message": "Option list not found.", "error_code": "NOT_FOUND"}
        if ol.closed:
            return {
                "success": False,
                "message": f"'{ol.name}' is a fixed vocabulary — server logic compares against its exact codes, so items cannot be added. Labels and order are still editable.",
                "error_code": "FORBIDDEN",
            }
        code = (data.get("code") or "").strip()
        if code and ol.items.filter(code=code).exists():
            return {"success": False, "message": f"Item code '{code}' already exists in this list.", "error_code": "VALIDATION_ERROR"}
        # Submissions store item codes, not labels (W-SYS-013) — a blank one would be
        # unreferenceable, so derive it from the label rather than persisting "".
        # LOWER_SNAKE is the vocabularies' own convention: an admin's addition has to
        # be indistinguishable from a seeded sibling in the Code column, in the
        # reference stream, and in every export that carries the code.
        code = code or derive_code(data["label_en"], taken=lambda c: ol.items.filter(code=c).exists(), style=LOWER_SNAKE)
        # Append to the end: one past the current maximum, rather than `count()`,
        # which repeats an existing position as soon as an item has been deleted and
        # silently re-sorts the list the admin just arranged.
        top = ol.items.aggregate(top=Max("sort_order"))["top"]
        item = OptionItem.objects.create(
            option_list=ol,
            code=code,
            label_en=data["label_en"],
            label_ha=data.get("label_ha", ""),
            sort_order=data.get("sort_order", 0 if top is None else top + 1),
            created_by=requester if getattr(requester, "pk", None) else None,
        )
        _audit(requester, AuditVerb.CREATE, item, ip=ip, payload=data)
        return {"success": True, "message": "Option item added.", "http_status": 201, "data": _ser(item)}

    @staticmethod
    def update_item(requester, item_id, data, ip=None) -> dict:
        auth = _require_manage(requester)
        if not auth["success"]:
            return auth
        item = OptionItem.objects.filter(id=item_id).first()
        if not item:
            return {"success": False, "message": "Option item not found.", "error_code": "NOT_FOUND"}
        # An item code is immutable, full stop (W-SYS-013).
        #
        # This used to be allowed unless `reference_count(item) > 0` — a guard that
        # has never fired in production, because no reference checker is registered
        # for OptionItem, so the count is always 0. Building a real one would mean a
        # JSONB scan per item, and the serializer asks for it once *per row*.
        #
        # So the rule is structural instead. A code is what submissions, plan rows
        # and the option catalogue all store; renaming it silently orphans every one
        # of them. An admin who mistyped a code retires the item and adds a new one,
        # which costs a click and loses nothing. Labels and order stay editable —
        # relabelling is what an admin actually needs.
        if "code" in data and data["code"] != item.code:
            return {
                "success": False,
                "message": "An option code cannot change once it exists — retire this item and add a new one.",
                "error_code": "VALIDATION_ERROR",
            }
        # Labels and order are always editable (is_system items are relabel-only, which this allows).
        for field in ("label_en", "label_ha", "sort_order"):
            if field in data:
                setattr(item, field, data[field])
        item.save()
        _audit(requester, AuditVerb.UPDATE, item, ip=ip, payload=data)
        return {"success": True, "message": "Option item updated.", "data": _ser(item)}

    @staticmethod
    def set_item_active(requester, item_id, active: bool, ip=None) -> dict:
        auth = _require_manage(requester)
        if not auth["success"]:
            return auth
        item = OptionItem.objects.filter(id=item_id).select_related("option_list").first()
        if not item:
            return {"success": False, "message": "Option item not found.", "error_code": "NOT_FOUND"}
        if not active and item.option_list.closed:
            return {"success": False, "message": f"'{item.option_list.name}' is a fixed vocabulary — its items cannot be retired.", "error_code": "FORBIDDEN"}
        return _activate(requester, item, ip) if active else _deactivate(requester, item, ip)

    @staticmethod
    def delete_item(requester, item_id, ip=None) -> dict:
        """Retire an option item. **Never a hard delete** — see below.

        A hard delete was invisible to every handset, and worse than invisible: the
        reference stream decides whether anything changed by comparing the device's
        cursor against `MAX(updated_at)` over the rows that still exist
        (`reference_delta`). Deleting the row an admin had just been editing — the
        likeliest row to be the newest — moved that mark *backwards*, so the server
        answered "Reference data unchanged" on the very pull where it wasn't, and
        **suppressed every other pending reference change riding the same cursor**.
        Nothing could have told the device either way: option items are not in the
        tombstone loop, and the client only ever upserts them.

        Retiring is the mechanism that already works end to end. `active=False`
        bumps `updated_at`, the snapshot re-sends, and the handset's option catalogue
        keeps the row for labels while excluding it from pickers — so a historical
        answer still reads correctly and nobody can choose it again.

        Geo nodes and the flat registries keep their hard delete (`_delete`): they
        have registered reference-count guards and real tombstones, and removing an
        unreferenced ward is deliberate and tested.
        """
        auth = _require_manage(requester)
        if not auth["success"]:
            return auth
        item = OptionItem.objects.filter(id=item_id).select_related("option_list").first()
        if not item:
            return {"success": False, "message": "Option item not found.", "error_code": "NOT_FOUND"}
        if item.is_system or item.option_list.closed:
            return {"success": False, "message": "This is a fixed vocabulary — its items cannot be retired.", "error_code": "FORBIDDEN"}
        if not item.active:
            return {"success": True, "message": "Option item already retired.", "data": _ser(item)}
        item.active = False
        item.save(update_fields=["active", "updated_at"])
        # The verb stays DELETE: it records what the admin asked for, which is what
        # an audit trail is for. The mechanism is in the metadata.
        _audit(requester, AuditVerb.DELETE, item, ip=ip, extra={"action": "retire", "mechanism": "deactivate"})
        return {"success": True, "message": "Option item retired.", "data": _ser(item)}

    @staticmethod
    def reorder_items(requester, list_id, ids: list, ip=None) -> dict:
        auth = _require_manage(requester)
        if not auth["success"]:
            return auth
        ol = OptionList.objects.filter(id=list_id).first()
        if not ol:
            return {"success": False, "message": "Option list not found.", "error_code": "NOT_FOUND"}
        return _reorder(requester, OptionItem, ids, ip)


# --------------------------------------------------------------------------- #
# Reference sync stream source (/sync/reference — architecture §7.1, M-SYS-011)
# --------------------------------------------------------------------------- #
#: Every column a handset reads off a reference row, plus the parent it points at.
#: `referenced_count` is deliberately absent: it is an admin-screen figure that
#: costs several COUNT queries **per row**, no handset has ever read it, and with
#: the eHA settlement list loaded (~300k rows, phase 61) it was what turned this
#: stream into a 264-second request that no gateway lets finish.
_SYNC_COLUMNS = ("id", "code", "name_en", "name_ha", "active", "sort_order", "is_system")
_GEO_SYNC_PARENT = {"state": "country", "lga": "state", "ward": "lga", "settlement": "ward"}

#: Settlements per `/sync/settlements` page: default and ceiling. ~250 bytes a row
#: as JSON, so the default is about half a megabyte — one comfortable round trip
#: on a poor 3G link, and a single SQLite transaction on the handset.
SETTLEMENT_PAGE_DEFAULT = 2000
SETTLEMENT_PAGE_MAX = 5000


def _geo_sync_rows(kind: str, qs):
    """`(active, row)` per geo node, straight from `values()` — no model, no serializer.

    The row has the shape the serializer always produced for the stream (ids as
    strings, the parent under its own name), minus `referenced_count`.
    """
    parent = _GEO_SYNC_PARENT[kind]
    for v in qs.order_by().values(*_SYNC_COLUMNS, f"{parent}_id").iterator(chunk_size=5000):
        parent_id = v.pop(f"{parent}_id")
        v["id"] = str(v["id"])
        v[parent] = str(parent_id) if parent_id else None
        yield v["active"], v


def _project_state_ids(requester) -> Optional[set]:
    """The states the caller's assigned projects cover, or None when that is unknown.

    None — no assignment, or no project resolver registered — means "do not narrow",
    so the caller falls back to the plain access scope. A handset session always has
    an assignment (contract §7.8), so on the stream this is the normal path.
    """
    from identity.services import assigned_project_ids, resolve_projects

    ids = assigned_project_ids(requester)
    if not ids:
        return None
    states = {str(s["id"]) for p in resolve_projects(ids) for s in (p.get("states") or [])}
    return states or None


def sync_settlement_queryset(requester):
    """Settlements a handset should hold: its access scope ∩ its projects' states.

    Access scope alone is not enough. A worker with no geo assignment is
    instance-wide by design (`scope_queryset`), and instance-wide is now the whole
    eHA master list — every settlement in Nigeria — when the worker's project
    covers one or two states. The project's states are the geography a capture can
    actually be filed in (W-SYS-023), so they bound what the picker needs.
    """
    qs = scope_queryset(requester, Settlement.objects.all(), state_field="ward__lga__state_id", lga_field="ward__lga_id", ward_field="ward_id")
    states = _project_state_ids(requester)
    if states is not None:
        qs = qs.filter(ward__lga__state_id__in=states)
    return qs


def settlement_scope_key(requester) -> str:
    """A short fingerprint of what `sync_settlement_queryset` selects.

    Carried in the settlement cursor: when a worker is re-assigned, rows move into
    scope with an old `updated_at` that a keyset cursor would step over forever, so
    a changed key restarts the stream from the top with `reset: true`.
    """
    import hashlib

    from identity.services import geo_scope_signature

    parts = (geo_scope_signature(requester), tuple(sorted(_project_state_ids(requester) or ())))
    return hashlib.sha1(repr(parts).encode()).hexdigest()[:16]


def _reference_querysets(requester, *, include_settlements: bool = True) -> dict:
    """Geo (geo-scoped via scope_queryset) + flat registries the device caches."""
    qs = {
        "state": scope_queryset(requester, State.objects.all(), state_field="id"),
        "lga": scope_queryset(requester, LGA.objects.all(), state_field="state_id"),
        "ward": scope_queryset(requester, Ward.objects.all(), state_field="lga__state_id", lga_field="lga_id"),
        "regulatory-authority": RegulatoryAuthority.objects.all(),
        "organization": ExternalOrganization.objects.all(),
        "health-facility": HealthFacility.objects.select_related("lga"),
    }
    if include_settlements:
        qs["settlement"] = sync_settlement_queryset(requester)
    return qs


def reference_delta(requester, since_ts=None, *, include_settlements: bool = True) -> dict:
    """Geo registries + option lists for the /sync/reference stream (M-SYS-011).

    Reference data changes rarely (P-QA-5) and must yield offline-complete pickers,
    so this delivers a full server-authoritative snapshot whenever anything in scope
    has changed since `since_ts`, and nothing when the device is already current.
    Deactivated entries (active=False) are emitted as tombstones so the device drops
    them, and so are rows hard-deleted since `since_ts` (`ReferenceDeletion`).
    `high_water` is the latest change across all reference tables (incl. option
    items and deletions) — syncapi turns it into the next cursor. Scoring weight-sets (Phase 8) are
    layered on by syncapi as a reserved, currently-empty key.

    `include_settlements=False` is for a handset that pages settlements on their
    own stream (`settlement_page`, contract §7.19): they then neither ride in this
    snapshot nor move its high-water, so a settlement edit does not make every
    such handset re-download the rest of the reference data.
    """
    if not _authenticated(requester):
        return {"success": False, "message": "Authentication required.", "error_code": "UNAUTHORIZED"}
    from .serializers import OptionListSerializer

    querysets = _reference_querysets(requester, include_settlements=include_settlements)
    option_lists = OptionList.objects.all()
    deletions = ReferenceDeletion.objects.all() if include_settlements else ReferenceDeletion.objects.exclude(kind="settlement")

    stamps = [qs.aggregate(m=Max("updated_at"))["m"] for qs in querysets.values()]
    stamps.append(option_lists.aggregate(m=Max("updated_at"))["m"])
    stamps.append(OptionItem.objects.aggregate(m=Max("updated_at"))["m"])  # item edits move the high-water
    stamps.append(deletions.aggregate(m=Max("created_at"))["m"])  # so does a hard delete
    stamps = [s for s in stamps if s is not None]
    high_water = max(stamps) if stamps else None
    hw_iso = high_water.isoformat() if high_water else (since_ts.isoformat() if since_ts else None)

    changed = since_ts is None or (high_water is not None and since_ts < high_water)
    if not changed:
        return {"success": True, "message": "Reference data unchanged.", "data": {"items": [], "tombstones": [], "high_water": hw_iso, "changed": False}}

    items, tombstones = [], []
    for kind, qs in querysets.items():
        if kind in _GEO_SYNC_PARENT:
            rows = _geo_sync_rows(kind, qs)
        else:
            rows = ((getattr(obj, "active", True), _ser_for_sync(obj)) for obj in qs)
        for active, row in rows:
            if active:
                items.append({"kind": kind, **row})
            else:
                tombstones.append({"kind": kind, "id": str(row["id"])})
    deleted = deletions
    if since_ts is not None:
        deleted = deleted.filter(created_at__gt=since_ts)
    tombstones.extend({"kind": d.kind, "id": str(d.entity_id)} for d in deleted)
    for ol in option_lists:
        items.append({"kind": "option_list", **OptionListSerializer(ol).data})

    return {"success": True, "message": "Reference data retrieved.", "data": {"items": items, "tombstones": tombstones, "high_water": hw_iso, "changed": True}}


def _ser_for_sync(obj: Any) -> dict:
    """`_ser` without `referenced_count` — see `_SYNC_COLUMNS` for why."""
    from . import serializers as S

    mapping = {
        RegulatoryAuthority: S.RegulatoryAuthoritySerializer,
        ExternalOrganization: S.ExternalOrganizationSerializer,
        HealthFacility: S.HealthFacilitySerializer,
    }
    return mapping[type(obj)](obj, context={"for_sync": True}).data


def settlement_page(requester, *, since_ts=None, since_id: str = "", deleted_since=None, limit: int = SETTLEMENT_PAGE_DEFAULT) -> dict:
    """One page of the caller's settlements, keyset-paged on `(updated_at, id)`.

    The paged twin of the `settlement` kind in `reference_delta` (contract §7.19).
    Unlike that snapshot this is a true delta: a page carries only rows changed
    after the cursor, and `complete` says whether the stream is drained.

    Deactivated rows come back as tombstones in their keyset position, so a
    retirement reaches a device exactly once. Hard deletions are on another clock
    (`ReferenceDeletion.created_at`), so they carry their own high-water,
    `deleted_hw`, which syncapi keeps beside the keyset position in the cursor.
    """
    if not _authenticated(requester):
        return {"success": False, "message": "Authentication required.", "error_code": "UNAUTHORIZED"}
    limit = max(1, min(int(limit or SETTLEMENT_PAGE_DEFAULT), SETTLEMENT_PAGE_MAX))

    qs = sync_settlement_queryset(requester).order_by("updated_at", "id")
    if since_ts is not None:
        qs = qs.filter(Q(updated_at__gt=since_ts) | Q(updated_at=since_ts, id__gt=since_id))
    page = list(qs.values(*_SYNC_COLUMNS, "ward_id", "updated_at")[: limit + 1])
    complete = len(page) <= limit
    page = page[:limit]

    items, tombstones = [], []
    for v in page:
        row = {k: v[k] for k in _SYNC_COLUMNS}
        row["id"] = str(v["id"])
        row["ward"] = str(v["ward_id"])
        if v["active"]:
            items.append({"kind": "settlement", **row})
        else:
            tombstones.append({"kind": "settlement", "id": row["id"]})

    deleted = ReferenceDeletion.objects.filter(kind="settlement").order_by("created_at")
    if deleted_since is not None:
        deleted = deleted.filter(created_at__gt=deleted_since)
    elif since_ts is None:
        # A first pull holds nothing to delete; only move the high-water past them.
        deleted = deleted.none()
    deleted_rows = list(deleted.values("entity_id", "created_at"))
    tombstones.extend({"kind": "settlement", "id": str(d["entity_id"])} for d in deleted_rows)
    deleted_hw = ReferenceDeletion.objects.filter(kind="settlement").aggregate(m=Max("created_at"))["m"]
    if deleted_hw is None:
        deleted_hw = deleted_since

    last = page[-1] if page else None
    return {
        "success": True,
        "message": "Settlements retrieved.",
        "data": {
            "items": items,
            "tombstones": tombstones,
            "last": (last["updated_at"], str(last["id"])) if last else None,
            "deleted_hw": deleted_hw,
            "complete": complete,
        },
    }
