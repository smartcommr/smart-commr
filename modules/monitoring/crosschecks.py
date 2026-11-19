"""
Campaign-execution cross-check validators (M-REP-002) — pure module, no models.

REP-07 (tally) and REP-06 (non-compliance) carry arithmetic the JSON Schema
cannot express: a household's immunized count may not exceed its under-5 count,
a vaccine's used+returned may not exceed what was received, and revisit details
only exist once a household was actually revisited. The device blocks submit on
these rules and **the server mirrors them exactly** — same codes, same paths,
same plain-language messages — so a record that passed on-device is never
rejected on arrival for a rule the device could have caught, and a tampered or
stale-client payload is still refused.

The functions are pure (dict in, list of violations out) so the golden corpus at
``modules/monitoring/tests/golden/campaign_crosschecks/`` — shared verbatim with
the Flutter repo, the ScoringService precedent — runs without a database.

A violation is ``{"code", "path", "message"}``: `code` is machine-readable,
`path` is the "/"-joined payload path (same convention as
``forms_engine.services.validate`` errors), and `message` is the reviewer/field
worker sentence quoted in FR-M-050 ("Immunized cannot exceed children under 5 in
household 23").
"""

from typing import Any, Optional

# Machine codes. Additive only: the device switches on these.
CODE_NO_HOUSEHOLDS = "NO_HOUSEHOLDS"
CODE_NEGATIVE_COUNT = "NEGATIVE_COUNT"
CODE_IMMUNIZED_EXCEEDS_U5 = "IMMUNIZED_EXCEEDS_U5"
CODE_VIALS_EXCEED_RECEIVED = "VIALS_EXCEED_RECEIVED"
CODE_UNKNOWN_VACCINE = "UNKNOWN_VACCINE"
CODE_REVISIT_FIELDS_WITHOUT_REVISIT = "REVISIT_FIELDS_WITHOUT_REVISIT"
CODE_REVISIT_DATE_REQUIRED = "REVISIT_DATE_REQUIRED"
# REP-07 v2 (phase 47, M-REP-010): what the paper records at the door is checked at
# the door. Every rule below is skipped when its fields are absent, so a v1 payload —
# and the six v1 fixtures — produce exactly the violations they always did.
CODE_ZERO_DOSE_EXCEEDS_IMMUNIZED = "ZERO_DOSE_EXCEEDS_IMMUNIZED"
CODE_MISSED_EXCEEDS_UNIMMUNIZED = "MISSED_EXCEEDS_UNIMMUNIZED"
CODE_MISSED_REASON_REQUIRED = "MISSED_REASON_REQUIRED"
CODE_UNKNOWN_SITE_TYPE = "UNKNOWN_SITE_TYPE"
CODE_REVISIT_UNKNOWN_HOUSEHOLD = "REVISIT_UNKNOWN_HOUSEHOLD"

# Display labels for the `vaccine_types` option list (nOPV2/bOPV). Reference data
# owns the authoritative labels, but this module is deliberately DB-free: these
# are the message fallbacks, and the codes — not the labels — are the contract.
VACCINE_LABELS: dict[str, str] = {"nopv2": "nOPV2", "bopv": "bOPV"}

# The `out_of_house_site_types` list (REP-07 v2) — the paper's "Streets, Motor Parks,
# Playgrounds, Schools, Water points, Social events, etc." row. Same discipline as
# VACCINE_LABELS: codes are the contract, labels are message fallbacks.
SITE_TYPE_LABELS: dict[str, str] = {
    "street": "Street",
    "motor_park": "Motor park",
    "playground": "Playground",
    "school": "School",
    "water_point": "Water point",
    "social_event": "Social event",
    "other": "Other",
}

# Household marks (phase 47) — the paper's "put the sign beside each household
# number", derived from the counts and never tapped: N non-compliance, R revisit
# (child absent), Rx resolved on revisit, √ every under-5 immunized, — no under-5s.
MARK_TICK = "√"
MARK_REVISIT = "R"
MARK_NONCOMPLIANCE = "N"
MARK_RESOLVED = "Rx"
MARK_NONE = "—"

# Counter fields that may never be negative, with the label used in the message.
_TALLY_HOUSEHOLD_COUNTERS = (
    ("children_u5", "Children under 5"),
    ("children_immunized", "Immunized children"),
    ("zero_dose_0_11", "Zero-dose children 0–11 months"),
    ("zero_dose_12_59", "Zero-dose children 12–59 months"),
    ("children_absent", "Children absent"),
    ("children_noncompliant", "Non-compliant children"),
)
_TALLY_VIAL_COUNTERS = (("vials_received", "Vials received"), ("vials_used", "Vials used"), ("vials_returned", "Vials returned unused"))
_TALLY_GROUP_COUNTERS = (
    (
        "out_of_house",
        (
            ("streets", "Children immunized on streets"),
            ("parks", "Children immunized in parks"),
            ("schools", "Children immunized in schools"),
            ("water_points", "Children immunized at water points"),
            ("social_events", "Children immunized at social events"),
        ),
    ),
    ("zero_dose", (("months_0_11", "Zero-dose children 0–11 months"), ("months_12_59", "Zero-dose children 12–59 months"))),
)
_NC_ROW_COUNTERS = (
    ("children_absent_count", "Children absent"),
    ("children_noncompliant_count", "Non-compliant children"),
    ("children_immunized_on_revisit", "Children immunized on revisit"),
    ("children_not_immunized", "Children not immunized"),
)
# Revisit-only fields: present ⇒ the household must be marked revisited (M-REP-003).
_REVISIT_FIELDS = ("revisit_date", "children_immunized_on_revisit", "children_not_immunized", "who_intervened")


def _int(value: Any) -> Optional[int]:
    """Coerce a counter to int; None when absent or non-numeric (schema's job)."""
    if isinstance(value, bool) or value is None or value == "":
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _household_label(item: dict, index: int) -> str:
    """The number a field worker sees on the card: the recorded `n`, else 1-based."""
    n = _int(item.get("n"))
    return str(n if n is not None else index + 1)


def _answered(value: Any) -> bool:
    return value not in (None, "", [], {})


def is_yes(value: Any) -> bool:
    """`revisited` arrives as the yes/no option code (or a bool from a strict client)."""
    if isinstance(value, bool):
        return value
    return str(value or "").strip().lower() in ("yes", "true", "y")


def _v(code: str, path: str, message: str) -> dict:
    return {"code": code, "path": path, "message": message}


def check_tally(payload: dict) -> list[dict]:
    """REP-07 cross-checks (M-REP-002). Ordered by payload position so the device
    and the server surface the *same* first violation."""
    violations: list[dict] = []
    payload = payload or {}

    households = payload.get("households") or []
    if not households:
        violations.append(_v(CODE_NO_HOUSEHOLDS, "households", "Record at least one household before submitting the tally."))
    for i, item in enumerate(households):
        item = item or {}
        label = _household_label(item, i)
        for key, field_label in _TALLY_HOUSEHOLD_COUNTERS:
            value = _int(item.get(key))
            if value is not None and value < 0:
                violations.append(_v(CODE_NEGATIVE_COUNT, f"households/{i}/{key}", f"{field_label} cannot be negative in household {label}."))
        u5 = _int(item.get("children_u5"))
        immunized = _int(item.get("children_immunized"))
        if u5 is not None and immunized is not None and immunized > u5:
            violations.append(_v(CODE_IMMUNIZED_EXCEEDS_U5, f"households/{i}/children_immunized", f"Immunized cannot exceed children under 5 in household {label}."))
        violations.extend(_check_household_v2(item, i, label, u5, immunized))

    for group, counters in _TALLY_GROUP_COUNTERS:
        values = payload.get(group) or {}
        for key, field_label in counters:
            value = _int(values.get(key))
            if value is not None and value < 0:
                violations.append(_v(CODE_NEGATIVE_COUNT, f"{group}/{key}", f"{field_label} cannot be negative."))

    for i, site in enumerate(payload.get("out_of_house_sites") or []):
        site = site or {}
        label = _household_label(site, i)
        code = str(site.get("site_type") or "")
        if code and code not in SITE_TYPE_LABELS:
            violations.append(_v(CODE_UNKNOWN_SITE_TYPE, f"out_of_house_sites/{i}/site_type", f"'{code}' is not a known site type."))
        value = _int(site.get("children_immunized"))
        if value is not None and value < 0:
            violations.append(_v(CODE_NEGATIVE_COUNT, f"out_of_house_sites/{i}/children_immunized", f"Children immunized cannot be negative at site {label}."))

    flagged = {str(_int(h.get("n")) if _int(h.get("n")) is not None else i + 1) for i, h in enumerate(households) if h and _missed(h) > 0}
    for i, row in enumerate(payload.get("revisits") or []):
        row = row or {}
        label = str(row.get("household_number") or i + 1)
        if _answered(row.get("household_number")) and str(row.get("household_number")).strip() not in flagged:
            violations.append(
                _v(
                    CODE_REVISIT_UNKNOWN_HOUSEHOLD,
                    f"revisits/{i}/household_number",
                    f"Household {label} was not flagged absent or non-compliant on this tally — record the children missed on its card, or remove the revisit.",
                )
            )
        violations.extend(_check_revisit_row(row, f"revisits/{i}", label))

    afp = _int((payload.get("surveillance") or {}).get("afp_cases_seen"))
    if afp is not None and afp < 0:
        violations.append(_v(CODE_NEGATIVE_COUNT, "surveillance/afp_cases_seen", "AFP cases seen cannot be negative."))

    for i, row in enumerate(payload.get("vaccine_accountability") or []):
        row = row or {}
        code = str(row.get("vaccine") or "")
        name = VACCINE_LABELS.get(code, code or "this vaccine")
        if code and code not in VACCINE_LABELS:
            violations.append(_v(CODE_UNKNOWN_VACCINE, f"vaccine_accountability/{i}/vaccine", f"'{code}' is not a known vaccine type."))
        for key, field_label in _TALLY_VIAL_COUNTERS:
            value = _int(row.get(key))
            if value is not None and value < 0:
                violations.append(_v(CODE_NEGATIVE_COUNT, f"vaccine_accountability/{i}/{key}", f"{field_label} cannot be negative for {name}."))
        received = _int(row.get("vials_received"))
        used = _int(row.get("vials_used")) or 0
        returned = _int(row.get("vials_returned")) or 0
        if received is not None and used + returned > received:
            violations.append(
                _v(
                    CODE_VIALS_EXCEED_RECEIVED,
                    f"vaccine_accountability/{i}/vials_used",
                    f"Vials used plus returned ({used} + {returned}) cannot exceed vials received ({received}) for {name}.",
                )
            )
    return violations


def check_noncompliance(payload: dict) -> list[dict]:
    """REP-06 cross-checks (M-REP-002/003): counters non-negative, and revisit
    details only on households actually revisited."""
    violations: list[dict] = []
    payload = payload or {}

    rows = payload.get("rows") or []
    if not rows:
        violations.append(_v(CODE_NO_HOUSEHOLDS, "rows", "Add at least one household row before submitting."))
    for i, row in enumerate(rows):
        row = row or {}
        label = str(row.get("household_number") or i + 1)
        for key, field_label in _NC_ROW_COUNTERS:
            value = _int(row.get(key))
            if value is not None and value < 0:
                violations.append(_v(CODE_NEGATIVE_COUNT, f"rows/{i}/{key}", f"{field_label} cannot be negative in household {label}."))
        violations.extend(_check_revisit_row(row, f"rows/{i}", label))
    return violations


def _check_revisit_row(row: dict, path: str, label: str) -> list[dict]:
    """The M-REP-003 pair, shared by REP-06 rows and the tally's same-day `revisits`:
    revisit details only once revisited, and a revisit always carries its date."""
    violations: list[dict] = []
    if not is_yes(row.get("revisited")):
        for key in _REVISIT_FIELDS:
            if _answered(row.get(key)):
                violations.append(_v(CODE_REVISIT_FIELDS_WITHOUT_REVISIT, f"{path}/{key}", f"Revisit details are only recorded once 'Revisited' is Yes — household {label}."))
    elif not _answered(row.get("revisit_date")):
        violations.append(_v(CODE_REVISIT_DATE_REQUIRED, f"{path}/revisit_date", f"Enter the revisit date for household {label} — it is marked revisited."))
    return violations


def _missed(item: dict) -> int:
    """Children absent + non-compliant on a household card (0 when v1 / unanswered)."""
    return (_int(item.get("children_absent")) or 0) + (_int(item.get("children_noncompliant")) or 0)


def _check_household_v2(item: dict, i: int, label: str, u5: Optional[int], immunized: Optional[int]) -> list[dict]:
    """REP-07 v2 door-side arithmetic. Each rule needs its own fields answered, so a v1
    card (two counters) contributes nothing here."""
    violations: list[dict] = []
    zd_0_11, zd_12_59 = _int(item.get("zero_dose_0_11")), _int(item.get("zero_dose_12_59"))
    if immunized is not None and (zd_0_11 is not None or zd_12_59 is not None) and (zd_0_11 or 0) + (zd_12_59 or 0) > immunized:
        violations.append(
            _v(
                CODE_ZERO_DOSE_EXCEEDS_IMMUNIZED,
                f"households/{i}/zero_dose_0_11",
                f"Zero-dose children ({zd_0_11 or 0} + {zd_12_59 or 0}) cannot exceed children immunized ({immunized}) in household {label}.",
            )
        )
    absent, noncompliant = _int(item.get("children_absent")), _int(item.get("children_noncompliant"))
    if u5 is not None and immunized is not None and immunized <= u5 and (absent is not None or noncompliant is not None):
        unimmunized = u5 - immunized
        if (absent or 0) + (noncompliant or 0) > unimmunized:
            violations.append(
                _v(
                    CODE_MISSED_EXCEEDS_UNIMMUNIZED,
                    f"households/{i}/children_absent",
                    f"Absent plus non-compliant children ({absent or 0} + {noncompliant or 0}) cannot exceed the children not immunized ({unimmunized}) in household {label}.",
                )
            )
    if absent is not None and absent > 0 and not _answered(item.get("absent_reason_code")):
        violations.append(_v(CODE_MISSED_REASON_REQUIRED, f"households/{i}/absent_reason_code", f"Choose why the children were absent in household {label}."))
    if noncompliant is not None and noncompliant > 0 and not _answered(item.get("noncompliance_reason_code")):
        violations.append(_v(CODE_MISSED_REASON_REQUIRED, f"households/{i}/noncompliance_reason_code", f"Choose the reason for non-compliance in household {label}."))
    return violations


def household_mark(item: dict, revisit: Optional[dict] = None) -> list[str]:
    """The paper's sign beside the household number, derived — never tapped.

    `N` when a child was non-compliant, `R` when a child was absent (a revisit is
    due); both when both. `Rx` replaces them once a revisit resolved the household
    (revisited = yes with ≥1 child immunized). With nothing missed: `√` when every
    under-5 was immunized, `—` when the household had no under-5s, and no mark at
    all on a v1-style card that was only partly immunized (nothing was recorded
    about why). Mirrored on the device for the card badge and by the export."""
    item = item or {}
    u5, immunized = _int(item.get("children_u5")), _int(item.get("children_immunized"))
    marks: list[str] = []
    if (_int(item.get("children_noncompliant")) or 0) > 0:
        marks.append(MARK_NONCOMPLIANCE)
    if (_int(item.get("children_absent")) or 0) > 0:
        marks.append(MARK_REVISIT)
    if marks:
        if revisit and is_yes(revisit.get("revisited")) and (_int(revisit.get("children_immunized_on_revisit")) or 0) > 0:
            return [MARK_RESOLVED]
        return marks
    if u5 is not None and u5 == 0:
        return [MARK_NONE]
    if u5 is not None and immunized is not None and immunized >= u5:
        return [MARK_TICK]
    return []
