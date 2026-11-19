"""
Row JSON schemas for the web-owned plan grids (MOB-08 · MOB-14 · MOB-15).

These grids are captured directly on the web, so — unlike the forms_engine
mobile schemas — the row shapes live here and are validated per-row with
jsonschema. `validate_rows` returns errors addressed by (row index, column) so
the RepeatableGrid can highlight the offending cell (W-UI-004, Phase-10
acceptance).

One row may now arrive from a handset instead: MOB-08 gained a single-activity
mobile capture (`mob08_activity`, W-MOB08-040) whose approved payload is appended
here as a row. The grid is still web-owned; the handset adds to it, it does not
author it.
"""

import re

from jsonschema import Draft202012Validator

# --- MOB-08 Action Planning row -------------------------------------------- #
ACTION_ROW = {
    "type": "object",
    "properties": {
        "activity": {"type": "string", "minLength": 1},
        "objective": {"type": "string"},
        "responsible_person_team": {"type": "string"},
        "resources_needed": {"type": "string"},
        "partners_stakeholders": {"type": "string"},
        "timeline": {"type": "string"},
        "expected_outcome": {"type": "string"},
        "key_indicators": {"type": "string"},
        "status": {"type": "string"},  # codes from `plan_activity_status` (PLAN_OPTION_LISTS)
        "mov": {"type": "string"},
    },
    "required": ["activity"],
    "additionalProperties": True,
}

# --- MOB-14 Community Resource Mobilization Plan row ------------------------ #
RESMOB_ROW = {
    "type": "object",
    "properties": {
        "goal": {"type": "string"},
        "objectives": {"type": "string", "minLength": 1},
        "target_community": {"type": "string"},
        "stakeholder": {"type": "string"},
        "roles_responsibilities": {"type": "string"},
        "mobilization_strategies": {"type": "array", "items": {"type": "string"}},
        "activities": {"type": "string"},
        "resources": {"type": "string"},
        "sources_of_resource": {"type": "string"},
        "timeline": {"type": "string"},
        "expected_outcomes": {"type": "string"},
        "sustainability_measures": {"type": "string"},
    },
    "required": ["objectives"],
    "additionalProperties": True,
}

# --- MOB-15 Advocacy & Resource Mobilization row --------------------------- #
ADVOCACY_ROW = {
    "type": "object",
    "properties": {
        "objective": {"type": "string", "minLength": 1},
        "target_stakeholder": {"type": "string"},
        "type": {"type": "string"},
        "contact_person": {"type": "string"},
        "method_used": {"type": "string"},
        "date_of_engagement": {"type": "string"},
        "requested_resource": {"type": "string"},
        "progress_status": {"type": "string"},
        "actual_contribution": {"type": ["string", "number"]},
        "use_of_resource": {"type": "string"},
        "impact_result": {"type": "string"},
        "follow_up_action": {"type": "string"},
        "responsible_person": {"type": "string"},
        "notes": {"type": "string"},
    },
    "required": ["objective"],
    "additionalProperties": True,
}

# Shared multi-enum code lists (mirror the TextChoices in enums.py). Named here
# to keep the row schemas readable and under the 200-char line limit.
# The hand-written vocabularies these grids used to pin are gone: refdata owns the
# codes now (see PLAN_OPTION_LISTS below). They are worth recording as the reason,
# because they were the clearest case for the change in the whole codebase —
# `_DEPLOYMENT_CHANNELS` and `_COMMS_CHANNELS` both nominally meant refdata's
# `communication_channels`, and all three disagreed:
#
#   refdata            deployment          comms
#   sms_text_messages  sms                 sms
#   phone_calls        phone_call          phone_calls
#   community_meetings community_meeting   community_meetings
#   religious_leaders  religious_leader    religious_leaders
#   door_to_door_…     door_to_door        (absent)
#
# One vocabulary, transcribed three times, never compared — the same shape as D1's
# improved-water codes and MOB-02's enum drift.

# --- MOB-16 Community Deployment Plan row ---------------------------------- #
DEPLOYMENT_ROW = {
    "type": "object",
    "properties": {
        "goal": {"type": "string", "minLength": 1},
        "team": {"type": "string"},
        "location": {"type": "string"},
        "activity_schedule": {"type": "string"},
        "resource_allocation": {"type": "string"},
        "engagement_strategy": {"type": "array", "items": {"type": "string"}},
        "training_orientation_needed": {"type": "string"},
        "communication_channels": {"type": "array", "items": {"type": "string"}},
        "monitoring_tools": {"type": "string"},
        "risk_identified": {"type": "string"},
        "risk_mitigation": {"type": "string"},
        "reporting_strategy": {"type": "string"},
        "community_feedback": {"type": "string"},
        "transition_strategy": {"type": "string"},
    },
    "required": ["goal"],
    "additionalProperties": True,
}

# --- MOB-17 Communication & Dissemination Plan row ------------------------- #
COMMS_ROW = {
    "type": "object",
    "properties": {
        "objectives": {"type": "string", "minLength": 1},
        "target_audiences": {"type": "string"},
        "key_messages": {"type": "string"},
        "languages": {"type": "array", "items": {"type": "string"}},
        "channels": {"type": "array", "items": {"type": "string"}},
        "message_frequency": {"type": "string"},
        "engagement_method": {"type": "array", "items": {"type": "string"}},
        "feedback_mechanisms": {"type": "string"},
        "inclusivity_measures": {"type": "string"},
        "challenges": {"type": "string"},
        "documentation_reporting": {"type": "string"},
        "responsible_person": {"type": "string"},
    },
    "required": ["objectives"],
    "additionalProperties": True,
}

# --- MOB-18 Program Transition Road Map row -------------------------------- #
# timeline is a month-range → two "YYYY-MM" strings driving the detail Gantt strip.
TRANSITION_ROW = {
    "type": "object",
    "properties": {
        "activity": {"type": "string", "minLength": 1},
        "description_of_action": {"type": "string"},
        "transition_milestone": {"type": "string"},
        "responsible_persons_team": {"type": "string"},
        "timeline_start": {"type": "string"},
        "timeline_end": {"type": "string"},
    },
    "required": ["activity"],
    "additionalProperties": True,
}

# --- MOB-19 Sustainability Readiness row (one per fixed area) --------------- #
# Ten fixed areas, canonical codes — the fixed-grid invariant keys on `area`.
SUSTAINABILITY_AREAS = [
    ("community_ownership", "Community Ownership"),
    ("leadership_governance", "Leadership & Governance"),
    ("funding_resource_mobilization", "Funding & Resource Mobilization"),
    ("capacity_building", "Capacity Building"),
    ("government_engagement", "Government Engagement"),
    ("partnerships_networking", "Partnerships & Networking"),
    ("monitoring_documentation", "Monitoring & Documentation"),
    ("resource_management_maintenance", "Resource Management & Maintenance"),
    ("community_contribution", "Community Contribution"),
    ("risk_management", "Risk Management"),
]
SUSTAINABILITY_AREA_CODES = [code for code, _ in SUSTAINABILITY_AREAS]

SUSTAINABILITY_ROW = {
    "type": "object",
    "properties": {
        "area": {"type": "string", "enum": SUSTAINABILITY_AREA_CODES},
        # `minLength` keeps what the enum was quietly also doing: its codes never
        # included `""`, so a blank readiness was invalid, and MOB-19 requires one per
        # row. The vocabulary moved to refdata; the *shape* rule stays here, which is
        # the right split — a blank is not a wrong code, it is an unanswered cell.
        "readiness_status": {"type": "string", "minLength": 1},  # codes from `readiness_status`
        "gap_identified": {"type": "string"},
        "milestone": {"type": "string"},
        "strategy_approach": {"type": "string"},
        "responsible_stakeholders": {"type": "string"},
        "resource_support_needed": {"type": "string"},
        "source_of_resource": {"type": "string"},
        "timeline": {"type": "string"},
    },
    "required": ["area", "readiness_status"],
    "additionalProperties": True,
}


_SUSTAINABILITY_BLANK_COLS = ("gap_identified", "milestone", "strategy_approach", "responsible_stakeholders", "resource_support_needed", "source_of_resource", "timeline")


def seed_sustainability_rows() -> list:
    """The ten fixed area rows a new Sustainability plan is created with (MOB-19).

    Mints row ids here rather than leaving it to the next save: `get_plan` persists
    these on first read, so they are a write path to `rows` like any other.
    """
    rows = [{"area": code, "readiness_status": "", **{col: "" for col in _SUSTAINABILITY_BLANK_COLS}} for code in SUSTAINABILITY_AREA_CODES]
    return ensure_row_ids(rows)[0]


# --------------------------------------------------------------------------- #
# Row identity (W-MOB08-050)
# --------------------------------------------------------------------------- #
ROW_ID_KEY = "row_id"


def ensure_row_ids(rows) -> tuple[list, int]:
    """Give every row a stable, unique `row_id`. Returns (rows, minted_count).

    Plan rows were positional until 2026-08-26: identity was "the third row", so a
    tracker seeded from a plan could only record which *activity text* it came from,
    and renaming an activity orphaned its tracker row. This is the identity the
    MON-01 sync matches on (`source_link.plan_row_id`).

    Structural, not content: `row_id` is deliberately absent from `PLAN_COLUMNS`
    (so it reaches no export and no PDF) and from `ROW_SCHEMAS` (so `validate_rows`
    can never address an error to a column the grid has no cell for — that error
    would be invisible on screen and would still block finalize).

    **A duplicate id re-mints the later occurrence, never the earlier.** The grid's
    "Duplicate row" is `{...rows[r]}`, which copies `row_id` verbatim and inserts the
    copy after the original — so without first-wins, duplicating a tracked row would
    give two plan rows one identity and the tracker sync would adopt an arbitrary
    one. First-wins leaves the original's tracker link intact and treats the copy as
    the new row it is.

    Non-dict entries pass through untouched; `validate_rows` already reports them.
    Idempotent.
    """
    from common.mixins import uuid7

    out, seen, minted = [], set(), 0
    for row in rows or []:
        if not isinstance(row, dict):
            out.append(row)
            continue
        row = dict(row)
        current = str(row.get(ROW_ID_KEY) or "").strip()
        if not current or current in seen:
            current = str(uuid7())
            minted += 1
        row[ROW_ID_KEY] = current
        seen.add(current)
        out.append(row)
    return out, minted


# Every row schema is `additionalProperties: True`, which is what lets the
# structural keys (`row_id`, and `provenance` on a field-captured row) ride along
# without being declared. If one is ever tightened to `additionalProperties: False`,
# both keys must join its `properties` in the same change — otherwise every row
# starts failing with an error addressed to no column at all.
ROW_SCHEMAS = {
    "action": ACTION_ROW,
    "resource_mobilization": RESMOB_ROW,
    "advocacy": ADVOCACY_ROW,
    "deployment": DEPLOYMENT_ROW,
    "comms": COMMS_ROW,
    "transition": TRANSITION_ROW,
    "sustainability": SUSTAINABILITY_ROW,
}

#: plan kind -> {column: option list code}.
#:
#: The forms_engine documents derive this from their render block's `options.source`;
#: a plan grid has no render block, so the binding has to be stated. Stating it is no
#: worse — it is the pairing a human intended, and a column that quietly loses its
#: list shows up as an edit here.
#:
#: `sustainability.area` is deliberately absent: it keeps its `enum`, because it is
#: not really a vocabulary but the key of MOB-19's fixed ten-row grid, and
#: `save_plan` compares rows against `SUSTAINABILITY_AREA_CODES` directly.
PLAN_OPTION_LISTS: dict[str, dict[str, str]] = {
    "action": {"status": "plan_activity_status"},
    "resource_mobilization": {"mobilization_strategies": "mobilization_strategies"},
    "advocacy": {"type": "advocacy_stakeholder_type", "progress_status": "progress_status"},
    "deployment": {"engagement_strategy": "engagement_strategy", "communication_channels": "communication_channels"},
    "comms": {
        "languages": "comms_languages",
        "channels": "communication_channels",
        "message_frequency": "message_frequency",
        "engagement_method": "engagement_strategy",
    },
    "sustainability": {"readiness_status": "readiness_status"},
}


# Ordered (key, label) columns per plan — drives Excel/CSV headers and the PDF table.
PLAN_COLUMNS = {
    "action": [
        ("activity", "Activity"), ("objective", "Objective"), ("responsible_person_team", "Responsible person/team"),
        ("resources_needed", "Resources needed"), ("partners_stakeholders", "Partners/stakeholders"), ("timeline", "Timeline"),
        ("expected_outcome", "Expected outcome"), ("key_indicators", "Key indicators"), ("status", "Status"), ("mov", "MOV"),
    ],
    "resource_mobilization": [
        ("goal", "Goal"), ("objectives", "Objectives"), ("target_community", "Target community"), ("stakeholder", "Stakeholder"),
        ("roles_responsibilities", "Roles & responsibilities"), ("mobilization_strategies", "Mobilization strategies"), ("activities", "Activities"),
        ("resources", "Resources"), ("sources_of_resource", "Sources of resource"), ("timeline", "Timeline"),
        ("expected_outcomes", "Expected outcomes"), ("sustainability_measures", "Sustainability measures"),
    ],
    "advocacy": [
        ("objective", "Objective"), ("target_stakeholder", "Target stakeholder"), ("type", "Type"), ("contact_person", "Contact person"),
        ("method_used", "Method used"), ("date_of_engagement", "Date of engagement"), ("requested_resource", "Requested resource"),
        ("progress_status", "Progress"), ("actual_contribution", "Actual contribution"), ("use_of_resource", "Use of resource"),
        ("impact_result", "Impact/result"), ("follow_up_action", "Follow-up action"), ("responsible_person", "Responsible person"), ("notes", "Notes"),
    ],
    "deployment": [
        ("goal", "Goal"), ("team", "Team"), ("location", "Location"), ("activity_schedule", "Activity schedule"), ("resource_allocation", "Resource allocation"),
        ("engagement_strategy", "Engagement strategy"), ("training_orientation_needed", "Training/orientation needed"), ("communication_channels", "Communication channels"),
        ("monitoring_tools", "Monitoring tools"), ("risk_identified", "Risk identified"), ("risk_mitigation", "Risk mitigation"),
        ("reporting_strategy", "Reporting strategy"), ("community_feedback", "Community feedback"), ("transition_strategy", "Transition strategy"),
    ],
    "comms": [
        ("objectives", "Objectives"), ("target_audiences", "Target audiences"), ("key_messages", "Key messages"), ("languages", "Languages"), ("channels", "Channels"),
        ("message_frequency", "Message frequency"), ("engagement_method", "Engagement method"), ("feedback_mechanisms", "Feedback mechanisms"),
        ("inclusivity_measures", "Inclusivity measures"), ("challenges", "Challenges"), ("documentation_reporting", "Documentation & reporting"), ("responsible_person", "Responsible person"),
    ],
    "transition": [
        ("activity", "Activity"), ("description_of_action", "Description of action"), ("transition_milestone", "Transition milestone"),
        ("responsible_persons_team", "Responsible persons/team"), ("timeline_start", "Timeline (from)"), ("timeline_end", "Timeline (to)"),
    ],
    "sustainability": [
        ("area", "Sustainability area"), ("readiness_status", "Readiness"), ("gap_identified", "Gap identified"), ("milestone", "Milestone"),
        ("strategy_approach", "Strategy/approach"), ("responsible_stakeholders", "Responsible stakeholders"), ("resource_support_needed", "Resource/support needed"),
        ("source_of_resource", "Source of resource"), ("timeline", "Timeline"),
    ],
}

PLAN_TITLES = {
    "action": "Action Plan",
    "resource_mobilization": "Community Resource Mobilization Plan",
    "advocacy": "Advocacy & Resource Mobilization",
    "deployment": "Community Deployment Plan",
    "comms": "Communication & Dissemination Plan",
    "transition": "Program Transition Road Map",
    "sustainability": "Sustainability Readiness Assessment & Plan",
}


def validate_rows(rows, schema: dict, kind: str = "") -> list:
    """Validate each row; return [{row, column, message}] with (row, column) addresses.

    `kind` opts a grid into the option-list check. The row schemas used to pin the
    vocabularies themselves, which meant an option an admin added was flagged as an
    invalid cell — in a grid that autosaves every ten seconds, so the red never
    cleared. refdata owns those codes now (`PLAN_OPTION_LISTS`), and this checks
    against it.

    Called without a `kind` the check is skipped, which keeps the signature
    backwards-compatible for callers that only want the shape.
    """
    validator = Draft202012Validator(schema)
    errors = []
    if not isinstance(rows, list):
        return [{"row": -1, "column": "", "message": "Rows must be a list."}]
    for index, row in enumerate(rows):
        if not isinstance(row, dict):
            errors.append({"row": index, "column": "", "message": "Row must be an object."})
            continue
        for err in sorted(validator.iter_errors(row), key=lambda e: list(e.path)):
            if err.path:
                column = str(err.path[0])
            elif err.validator == "required":
                match = re.search(r"'([^']+)'", err.message)  # "'activity' is a required property"
                column = match.group(1) if match else ""
            else:
                column = ""
            errors.append({"row": index, "column": column, "message": err.message})
    errors.extend(_option_code_errors(rows, kind))
    return errors


def _option_code_errors(rows, kind: str) -> list:
    """Check every option-list-bound cell against the live list (W-SYS-013).

    Addressed by (row, column) like every other error here, so the grid highlights the
    offending cell — a multi-select reports one error for the cell, not one per code,
    because the grid has no way to highlight an index inside a cell.

    Blank is unanswered, not invalid: several of these columns are optional and the
    grid writes `""` for a cleared select. Requiredness is the schema's business.
    """
    bindings = PLAN_OPTION_LISTS.get(kind) or {}
    if not bindings or not isinstance(rows, list):
        return []

    from refdata.services import option_item_codes

    known = option_item_codes(set(bindings.values()))
    errors = []
    for index, row in enumerate(rows):
        if not isinstance(row, dict):
            continue
        for column, list_code in bindings.items():
            raw = row.get(column)
            if raw is None or raw == "" or raw == []:
                continue
            allowed = known.get(list_code) or set()
            if not allowed:
                continue  # the list is not seeded on this instance; see forms_engine's note
            candidates = raw if isinstance(raw, list) else [raw]
            bad = [str(v) for v in candidates if str(v) and str(v) not in allowed]
            if bad:
                listed = ", ".join(f'"{code}"' for code in bad)
                errors.append({"row": index, "column": column, "message": f"{listed} is not an option for this column." if len(bad) == 1 else f"{listed} are not options for this column."})
    return errors
