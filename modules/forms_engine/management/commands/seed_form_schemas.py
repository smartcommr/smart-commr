"""
Seed + publish v1 form schemas for the mobile-captured tools (P-ADR-004).
Idempotent. MOB-05 is fully encoded from its SRD field table; the other
mobile-captured tools ship as permissive skeletons here and are fleshed out in
their own phases (7–9) — the engine holds them identically either way.

    python manage.py seed_form_schemas
"""

from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from common.validators import NG_PHONE_PATTERN

from forms_engine.models import FormSchema
from forms_engine.render_blocks import MOB04_COMMUNITY_SCHEMA, RENDER_REVISIONS, RENDERS
from forms_engine.rendering import validate_render

MOB05_STAKEHOLDER = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "type": "object",
    "title": "Stakeholder Identification & Mapping",
    "properties": {
        "community": {"type": "string", "description": "community id"},
        "name": {"type": "string", "minLength": 1},
        "sex": {"type": "string", "enum": ["male", "female"]},
        "age_category": {"type": "string"},
        "title_designation": {"type": "string"},
        "role_in_community": {"type": "string"},
        "contact": {"type": "string"},
        "is_primary": {"type": "boolean"},
        "is_secondary": {"type": "boolean"},
        "is_key": {"type": "boolean"},
        "influence_level": {"type": "string", "enum": ["high", "low"]},
        "interest_level": {"type": "string", "enum": ["high", "low"]},
        "reason": {"type": "string", "minLength": 1},
        "engagement_strategy": {"type": "array", "items": {"type": "string"}, "minItems": 1},
        "notes": {"type": "string"},
    },
    # quadrant is derived server-side (QuadrantService), not part of the payload.
    "required": ["community", "name", "influence_level", "interest_level", "reason", "engagement_strategy"],
    "additionalProperties": False,
}

# MOB-02 — Core Competency Screening (sections A–I). Geo references are reference
# ids (strings); multi-enum sections carry option codes matching mobilization.enums.
MOB02_SCREENING = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "type": "object",
    "title": "Core Competency Screening Tool for Community Mobilizers",
    "properties": {
        # Section A — bio-data
        "name": {"type": "string", "minLength": 1},
        "email": {"type": "string"},
        "phone": {"type": "string", "minLength": 1},
        "date_of_birth": {"type": "string"},
        "residential_address": {"type": "string"},
        # Section B — location/base (reference ids)
        "state": {"type": "string"},
        "lga": {"type": "string"},
        "ward": {"type": "string"},
        "settlement": {"type": "string"},
        "settlement_name": {"type": "string"},
        # Section C — qualification
        "qualifications": {"type": "array", "items": {"type": "string", "enum": ["ssce", "nce_ond", "hnd_bsc", "post_graduate", "others"]}, "minItems": 1},
        # Section D — trainings attended
        "trainings": {"type": "array", "items": {"type": "string", "enum": ["community_mobilization", "m_and_e", "stakeholder_engagement", "program_management", "report_writing", "strategic_planning"]}},  # noqa: E501
        # Section E — languages
        "languages": {"type": "array", "items": {"type": "string", "enum": ["hausa", "igbo", "yoruba", "pidgin", "fulfulde", "english", "others"]}, "minItems": 1},
        # Section F — core skills
        "core_skills": {"type": "array", "items": {"type": "string", "enum": ["information_technology", "inter_personal_communication", "decision_making", "analytical_skills", "problem_solving"]}},
        # Section G — IT skills
        "it_skills": {"type": "array", "items": {"type": "string", "enum": ["ms_word", "ms_excel", "ms_powerpoint"]}},
        # Section H — applications
        "applications": {"type": "array", "items": {"type": "string", "enum": ["kobo_collect", "commcare", "survey_cto", "odk", "dhis"]}},
        # Section I — years of experience
        "experience_band": {"type": "string", "enum": ["1-5", "5-10", "10-15", "15-20"]},
        # Free-text "Others (+text)" extras keyed by section.
        "details": {"type": "object"},
    },
    "required": ["name", "phone", "qualifications", "languages", "experience_band"],
    "additionalProperties": False,
}

# MOB-09 — Needs Assessment. The device captures the A–H section answers plus its
# own deficit-scoring output (weightset_version + normalized) so the server can
# recompute and flag mismatches (M-NFR-007). Sections stay open (many fields);
# the server scorer reads the ones it needs.
MOB09_NEEDS = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "type": "object",
    "title": "Community Needs Assessment Tool",
    "properties": {
        "community": {"type": "string"},
        "sections": {"type": "object"},
        "weightset_version": {"type": "integer", "minimum": 1},
        "normalized": {"type": "object"},
        "suggested_ranking": {"type": "array", "items": {"type": "string"}},
        "final_ranking": {"type": "array", "items": {"type": "string"}},
        "override_justification": {"type": "string"},
        "identified_needs": {"type": "object"},
        "completed_by": {"type": "object"},
    },
    # `community` required for the same reason as MOB-11/12, one step further:
    # the field contract in SRD-M §MOB-09 does not list the field at all, but the
    # render block publishes it and `materialize_needs_assessment` cannot do
    # anything without it — it logs "has no community — skipped" and drops the
    # approved assessment. A community-scoped record with no community is not a
    # record. Raised for the SRD to catch up.
    "required": ["community", "sections"],
    "additionalProperties": True,
}

# MOB-10 — Needs Prioritization. One item per identified need; the server ranks.
MOB10_PRIORITIZATION = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "type": "object",
    "title": "Community Needs Prioritization Tool",
    "properties": {
        "community": {"type": "string"},
        "assessment": {"type": "string"},
        "items": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "need": {"type": "string"},
                    "sector": {"type": "string"},
                    "negative_impact": {"type": "string", "enum": ["low", "medium", "high"]},
                    "actionable": {"type": "string", "enum": ["yes", "no"]},
                    "resources": {"type": "string", "enum": ["available", "need"]},
                },
                "required": ["need", "negative_impact", "actionable", "resources"],
            },
            "minItems": 1,
        },
    },
    # Same as MOB-09: unlisted in the field contract, published by the render
    # block, and required by `materialize_prioritization`. Note that MOB-10's
    # `assessment` reference does NOT imply it — a prioritization can be captured
    # against an assessment that is itself still in the outbox, so the server has
    # nothing to derive the community from at ingest.
    "required": ["community", "items"],
    "additionalProperties": True,
}

# MOB-07 — Community Resource Mapping (≥1 repeatable resource row).
MOB07_RESOURCE = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "type": "object",
    "title": "Community Resource Mapping template",
    "properties": {
        "community": {"type": "string"},
        "completed_by": {"type": "string"},
        "resources": {
            "type": "array",
            "minItems": 1,
            "items": {
                "type": "object",
                "properties": {
                    "resource_type_name": {"type": "string", "minLength": 1},
                    "available": {"type": ["boolean", "string"]},
                    "description": {"type": "string"},
                    "status": {"type": "string", "enum": ["functional", "non_functional", ""]},
                    "location": {"type": "string"},
                    "owned_managed_by": {"type": "string"},
                    "utilization_plan": {"type": "string"},
                },
                "required": ["resource_type_name"],
            },
        },
    },
    # The clearest of the three: SRD-M/W §MOB-07 says "community · Select ·
    # required" in as many words, and it has been optional since the document was
    # authored.
    "required": ["community", "resources"],
    "additionalProperties": True,
}

# MOB-11 — Problem Tree. Causes/effects are trees of AT MOST 2 levels: a node has
# text + optional children; children are leaves (no further nesting — enforced by
# additionalProperties:false on the child object).
_TREE_NODE = {
    "type": "object",
    "properties": {
        "text": {"type": "string", "minLength": 1},
        "children": {"type": "array", "items": {"type": "object", "properties": {"text": {"type": "string", "minLength": 1}}, "required": ["text"], "additionalProperties": False}},
    },
    "required": ["text"],
    "additionalProperties": False,
}
MOB11_PROBLEM_TREE = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "type": "object",
    "title": "Problem Tree Analysis",
    "properties": {
        "community": {"type": "string"},
        "core_problem": {"type": "string", "minLength": 1},
        "root_causes": {"type": "array", "minItems": 1, "items": _TREE_NODE},
        "effects": {"type": "array", "minItems": 1, "items": _TREE_NODE},
    },
    # `community` is required by the field contract (SRD-M/W §MOB-11) and by the
    # materializer, which drops a tree with no community with nothing but a log
    # line — the silent-loss shape D4 had. Requiring it here turns that into an
    # honest per-record rejection the worker can act on.
    "required": ["community", "core_problem", "root_causes", "effects"],
    "additionalProperties": True,
}

# MOB-12 — Problem Analysis (≥1 repeatable problem row).
MOB12_PROBLEM_ANALYSIS = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "type": "object",
    "title": "Community Problem Analysis template",
    "properties": {
        "community": {"type": "string"},
        "completed_by": {"type": "string"},
        "problems": {
            "type": "array",
            "minItems": 1,
            "items": {
                "type": "object",
                "properties": {
                    "stakeholder_name": {"type": "string"},
                    "reported_problem": {"type": "string", "minLength": 1},
                    "root_causes": {"type": "string"},
                    "consequences": {"type": "string"},
                    "category": {"type": "string", "enum": ["social", "institutional", "technical", ""]},
                    "priority_level": {"type": "string", "enum": ["high", "medium", "low", ""]},
                    "proposed_action": {"type": "string"},
                    "responsible_persons": {"type": "string"},
                    "timeline": {"type": "string"},
                },
                "required": ["reported_problem"],
            },
        },
    },
    # Same as MOB-11 for `community`; `completed_by` is "required" in the field
    # contract and the device fills it from the session, so asking for it costs
    # the worker nothing and keeps the row attributable.
    "required": ["community", "completed_by", "problems"],
    "additionalProperties": True,
}

# Permissive skeletons — none left in the mobilization set (all tools authored).
_SKELETON = {"$schema": "https://json-schema.org/draft/2020-12/schema", "type": "object"}

# code (internal slug) → (full display title from the source workbook, category, JSON Schema).
# MON-01 row delta (W-MON-001, M-MON01-030): a row-scoped update to a live
# Implementation Plan Tracker, carried on the ordinary sync batch. The server
# applies it and auto-approves the carrier (living documents don't queue for
# review); a stale row_version is rejected so the device re-applies.
MON01_ROW_UPDATE = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "type": "object",
    "title": "Implementation Tracker Row Update",
    "properties": {
        "tracker": {"type": "string", "description": "ImplementationTracker id"},
        "row_id": {"type": "string", "description": "target row_id (UUIDv7)"},
        "row_version": {"type": "integer", "minimum": 1},
        "changes": {"type": "object"},
    },
    "required": ["tracker", "row_id", "row_version", "changes"],
    "additionalProperties": False,
}

# MON-03 row delta (W-MON-003, M-MON03-030): the same behaviour class as MON-01
# above, against the Transition Tracker. A separate tool_code rather than a `kind`
# inside MON-01's payload, because the handler has to know which model the `tracker`
# uuid belongs to before it can look it up — and because a v1 handset that switches
# on a tool_code it knows must not be handed a second meaning for it.
MON03_ROW_UPDATE = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "type": "object",
    "title": "Transition Tracker Row Update",
    "properties": {
        "tracker": {"type": "string", "description": "TransitionTracker id"},
        "row_id": {"type": "string", "description": "target row_id (UUIDv7)"},
        "row_version": {"type": "integer", "minimum": 1},
        "changes": {"type": "object"},
    },
    "required": ["tracker", "row_id", "row_version", "changes"],
    "additionalProperties": False,
}

# MON-02 Supervision visit (one-shot mobile capture → materialized on approval).
# Item/object properties are declared (additionalProperties stays true) so the
# rendering contract can bind child fields without loosening old payloads.
MON02_SUPERVISION = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "type": "object",
    "title": "Monitoring & Supervision Checklist",
    "properties": {
        "community": {"type": "string"},
        "organization_name": {"type": "string"},
        "visit_date": {"type": "string"},
        "supervisors": {"type": "string"},
        "focus_areas": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "area": {"type": "string"},
                    "status": {"type": "string", "enum": ["done", "not_done", "not_applicable", ""]},
                    "observations": {"type": "string"},
                    "follow_up_action": {"type": "string"},
                },
                "additionalProperties": True,
            },
        },
        "general_comments": {"type": "string"},
        "prepared_by": {"type": "object", "properties": {"name": {"type": "string"}, "designation": {"type": "string"}}, "additionalProperties": True},
    },
    "required": ["community", "visit_date"],
    "additionalProperties": True,
}

# MON-04 Attendance venue capture (one-shot mobile capture → materialized).
MON04_ATTENDANCE = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "type": "object",
    "title": "Attendance Session",
    "properties": {
        "community": {"type": "string"},
        "activity_title": {"type": "string", "minLength": 1},
        "activity_location": {"type": "string"},
        "activity_start": {"type": "string"},
        "activity_end": {"type": "string"},
        "attendees": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "full_name": {"type": "string"},
                    "sex": {"type": "string", "enum": ["male", "female", ""]},
                    "special_need": {"type": "boolean"},
                    "location_community": {"type": "string"},
                    "organization": {"type": "string"},
                    "designation": {"type": "string"},
                    "phone": {"type": "string"},
                    "email": {"type": "string"},
                    "signature_present": {"type": "boolean"},
                },
                "additionalProperties": True,
            },
        },
    },
    "required": ["activity_title"],
    "additionalProperties": True,
}

# REP-07 House-to-House Tally Sheet (OPV) — one tally per DIP day, per team
# (ADD-REP §REP-07 field contract). The arithmetic JSON Schema cannot express
# (immunized ≤ under-5; used + returned ≤ received) lives in
# monitoring.crosschecks and runs on every ingest path (M-REP-002).
_COUNTER = {"type": "integer", "minimum": 0}
REP07_TALLY = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "type": "object",
    "title": "House-to-House Tally Sheet (OPV)",
    "properties": {
        "dip_day": {"type": "string", "description": "mobilization.DIPDayPlan id from the cached DIP schedule"},
        "implementation_date": {"type": "string"},
        "identifiers": {
            "type": "object",
            "properties": {
                "state": {"type": "string"}, "lga": {"type": "string"}, "ward": {"type": "string"}, "settlement": {"type": "string"},
                "team_code": {"type": "string"}, "vaccinator_names": {"type": "string"}, "recorder_name": {"type": "string"},
                "first_household_landmark": {"type": "string"}, "last_household_landmark": {"type": "string"},
            },
            "additionalProperties": True,
        },
        "households": {
            "type": "array",
            "minItems": 1,
            "items": {
                "type": "object",
                "properties": {"n": {"type": "integer", "minimum": 1}, "children_u5": _COUNTER, "children_immunized": _COUNTER},
                "required": ["n", "children_u5", "children_immunized"],
                "additionalProperties": True,
            },
        },
        "out_of_house": {
            "type": "object",
            "properties": {"streets": _COUNTER, "parks": _COUNTER, "schools": _COUNTER, "water_points": _COUNTER, "social_events": _COUNTER},
            "additionalProperties": True,
        },
        "zero_dose": {"type": "object", "properties": {"months_0_11": _COUNTER, "months_12_59": _COUNTER}, "additionalProperties": True},
        "surveillance": {"type": "object", "properties": {"afp_cases_seen": _COUNTER, "guinea_worm_seen": {"type": "boolean"}}, "additionalProperties": True},
        "vaccine_accountability": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"vaccine": {"type": "string", "enum": ["nopv2", "bopv"]}, "vials_received": _COUNTER, "vials_used": _COUNTER, "vials_returned": _COUNTER},
                "required": ["vaccine"],
                "additionalProperties": True,
            },
        },
        "supervisor_visits": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"supervisor_name": {"type": "string"}, "household_at_meet": _COUNTER, "household_at_leave": _COUNTER, "time": {"type": "string"}},
                "additionalProperties": True,
            },
        },
        # Device-computed from the day's linked REP-06 records; the server
        # recomputes it deterministically on approval (never trusted as truth).
        "revisit_summary": {"type": "object", "properties": {"identified": _COUNTER, "revisited_resolved": _COUNTER, "pending": _COUNTER}, "additionalProperties": True},
    },
    "required": ["dip_day", "implementation_date", "households", "surveillance", "vaccine_accountability"],
    "additionalProperties": True,
}

# REP-06 Non-Compliance / Child-Absent Redo — ≥1 household row, revisit fields
# unlocked by `revisited` (M-REP-003). `reason_code` carries a
# `noncompliance_reason_codes` item code; the list is a phase-15 placeholder eHA
# will confirm, so no enum is pinned here (codes stay editable without redeploy).
REP06_NONCOMPLIANCE = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "type": "object",
    "title": "Non-Compliance / Child-Absent Redo Form",
    "properties": {
        "dip_day": {"type": "string", "description": "mobilization.DIPDayPlan id from the cached DIP schedule"},
        "implementation_date": {"type": "string"},
        "rows": {
            "type": "array",
            "minItems": 1,
            "items": {
                "type": "object",
                "properties": {
                    "settlement": {"type": "string"},
                    "household_number": {"type": "string"},
                    "head_name": {"type": "string"},
                    "location_street": {"type": "string"},
                    "children_absent_count": _COUNTER,
                    "children_noncompliant_count": _COUNTER,
                    "reason_code": {"type": "string"},
                    "reason_other": {"type": "string"},
                    "revisited": {"type": "string", "enum": ["yes", "no", ""]},
                    "revisit_date": {"type": "string"},
                    "children_immunized_on_revisit": _COUNTER,
                    "children_not_immunized": _COUNTER,
                    "who_intervened": {"type": "string"},
                },
                "required": ["household_number"],
                "additionalProperties": True,
            },
        },
    },
    "required": ["dip_day", "implementation_date", "rows"],
    "additionalProperties": True,
}

# REP-07 v2 (phase 47, M-REP-010) — the day executed as it happens. What the paper
# tally records at the door is recorded at the door: per household the zero-dose
# children and the children missed (absent / non-compliant) with the NC-1 reason and
# head of household; out-of-house immunization is a second counter sequence of
# *sites* (one card per motor park, school, water point…); the same-day revisit
# outcomes ride the tally under `revisits`. `zero_dose` and `out_of_house` leave the
# document — the server derives both totals from the items on approval, so every
# reader of TallySheet.zero_dose / .out_of_house is unchanged. `day_summary` is the
# device-computed end-of-day summary (rule rep07_day_summary_v1); the server never
# reads it. v1 stays published and every payload captured under it validates against
# it (P-QA-5).
_HOUSEHOLD_V2 = {
    "type": "object",
    "properties": {
        "n": {"type": "integer", "minimum": 1},
        "children_u5": _COUNTER,
        "children_immunized": _COUNTER,
        "zero_dose_0_11": _COUNTER,
        "zero_dose_12_59": _COUNTER,
        "children_absent": _COUNTER,
        "children_noncompliant": _COUNTER,
        "head_name": {"type": "string"},
        "location_street": {"type": "string"},
        "absent_reason_code": {"type": "string"},
        "noncompliance_reason_code": {"type": "string"},
        "reason_other": {"type": "string"},
    },
    "required": ["n", "children_u5", "children_immunized"],
    "additionalProperties": True,
}
_REVISIT_ROW_V2 = {
    "type": "object",
    "properties": {
        "household_number": {"type": "string"},
        "revisited": {"type": "string", "enum": ["yes", "no", ""]},
        "revisit_date": {"type": "string"},
        "children_immunized_on_revisit": _COUNTER,
        "children_not_immunized": _COUNTER,
        "who_intervened_code": {"type": "string"},
        "who_intervened": {"type": "string"},
    },
    "required": ["household_number"],
    "additionalProperties": True,
}
REP07_TALLY_V2 = {
    **REP07_TALLY,
    "properties": {
        **{k: v for k, v in REP07_TALLY["properties"].items() if k not in ("out_of_house", "zero_dose", "revisit_summary")},
        "households": {"type": "array", "minItems": 1, "items": _HOUSEHOLD_V2},
        "out_of_house_sites": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"n": {"type": "integer", "minimum": 1}, "site_type": {"type": "string"}, "children_immunized": _COUNTER},
                "required": ["n", "site_type", "children_immunized"],
                "additionalProperties": True,
            },
        },
        "revisits": {"type": "array", "items": _REVISIT_ROW_V2},
        "day_summary": {"type": "object", "additionalProperties": True},
    },
}

# REP-06 v2 (phase 47) — the *revisit* tool. The households are flagged on the tally
# at the door; this form is for the revisit the paper says happens the same or the
# next day. `origin_tally_household_n` links a row back to the household card it was
# prefilled from; the single `reason_code` splits into the NC-1 form's two columns.
REP06_NONCOMPLIANCE_V2 = {
    **REP06_NONCOMPLIANCE,
    "title": "Revisits — Child Absent / Non-Compliance (IPD NC-1)",
    "properties": {
        **REP06_NONCOMPLIANCE["properties"],
        "rows": {
            "type": "array",
            "minItems": 1,
            "items": {
                "type": "object",
                "properties": {
                    **{k: v for k, v in REP06_NONCOMPLIANCE["properties"]["rows"]["items"]["properties"].items() if k != "reason_code"},
                    "origin_tally_household_n": {"type": "integer", "minimum": 1},
                    "absent_reason_code": {"type": "string"},
                    "noncompliance_reason_code": {"type": "string"},
                    "who_intervened_code": {"type": "string"},
                },
                "required": ["household_number"],
                "additionalProperties": True,
            },
        },
    },
}

# MOB-13 day plan — the field leg of the Detailed Implementation Plan (W-MOB13-050,
# M-MOB13-020). One submission is ONE day, attached to a DIP header the web planner
# created (`dip`), because the round, geo and team are a supervisor's facts and the
# day's settlement, route and targets are the team's. The materializer copies these
# properties onto a `DIPDayPlan` column by column, so the names are the model's.
_YES_NO = {"type": "string", "enum": ["yes", "no", ""]}
MOB13_DAY_PLAN = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "type": "object",
    "title": "Detailed Implementation Plan — Day Plan",
    "properties": {
        "dip": {"type": "string", "description": "mobilization.DIPlan id from the cached dip_plans inbox payload"},
        "day_date": {"type": "string", "minLength": 1},
        "settlement_name": {"type": "string", "minLength": 1},
        "distance_from_meeting_point": {"type": "string"},
        "estimated_travel_time": {"type": "string"},
        "transport": {"type": "string"},
        "settlement_profile": {"type": "string"},
        "scattered_households": _YES_NO,
        "scattered_household_heads": {
            "type": "array",
            "items": {"type": "object", "properties": {"head_name": {"type": "string"}}, "required": ["head_name"], "additionalProperties": True},
        },
        "high_risk": _YES_NO,
        "start_point": {"type": "string"},
        "via_midpoint": {"type": "string"},
        "end_point": {"type": "string"},
        "important_places": {
            "type": "array",
            "items": {"type": "object", "properties": {"type": {"type": "string"}, "details": {"type": "string"}}, "required": ["type"], "additionalProperties": True},
        },
        "team_meeting_point": {"type": "string"},
        "social_event": {"type": "string"},
        "households_planned": _COUNTER,
        "vaccine_doses_required": _COUNTER,
        "vials_given": _COUNTER,
        "safety_boxes": _COUNTER,
    },
    "required": ["dip", "day_date", "settlement_name"],
    "additionalProperties": True,
}

# MOB-13 day outcome — "was this day achieved?" (W-MOB13-060, M-MOB13-030). A
# row-delta-style system tool, never rendered: the handset's schedule card builds
# the payload itself, the server applies it inside the batch and auto-approves, and a
# stale `outcome_version` comes back with the current row (the MON-01 pattern).
# `status` carries its enum because it is a fixed vocabulary of the model, not an
# option list; `reason_code` is checked live against `day_outcome_reasons`.
MOB13_DAY_OUTCOME = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "type": "object",
    "title": "Day Plan Outcome",
    "properties": {
        "dip_day": {"type": "string", "description": "mobilization.DIPDayPlan id from the cached dip_schedule"},
        "outcome_version": {"type": "integer", "minimum": 1},
        "status": {"type": "string", "enum": ["achieved", "partially_achieved", "not_achieved"]},
        "reason_code": {"type": "string", "description": "day_outcome_reasons item code; required unless achieved (checked server-side)"},
        "comment": {"type": "string"},
    },
    "required": ["dip_day", "outcome_version", "status"],
    "additionalProperties": False,
}

# --------------------------------------------------------------------------- #
# Later published versions.
#
# A published schema is immutable (P-ADR-004): a rule change is a NEW ROW, never
# an edit. `/sync/schemas` ships every published row and the device caches by code
# with the highest version winning, so a device adopts v2 on its next pull while
# every record already captured stays bound to the version it was captured under
# (P-QA-5) and keeps validating against that version's rules.
# --------------------------------------------------------------------------- #

# v2 — the phone is an 11-digit Nigerian number.
#
# v1 asked only for a non-empty string, so a device (and, until this was fixed,
# the web form) could file a screening whose phone nobody can ring. The register
# links a Mobilizer *by phone*, so a junk number is a duplicate waiting to happen.
# The rule lives in the JSON-Schema half — the contract's validation truth, which
# the device mirrors locally — rather than as a render `constraints` entry, so the
# rendering contract itself is untouched and stays `rendering-v1`. The render block
# already labels the field "11-digit Nigerian number"; now the document enforces it.
MOB02_SCREENING_V2 = {
    **MOB02_SCREENING,
    "properties": {
        **MOB02_SCREENING["properties"],
        "phone": {
            "type": "string",
            "minLength": 1,
            "pattern": NG_PHONE_PATTERN,
            "description": "11-digit Nigerian number, e.g. 08012345678.",
        },
    },
}

# v3 — the screening asks for the person's discipline.
#
# A qualification says how far someone studied, not what: an HND in Engineering and
# one in Pharmacy screened as the same answer. `discipline` is one code from the
# admin-editable `disciplines` option list (Engineering, Mathematics, MBBS, Pharmacy,
# …), bound in MOB02_RENDER_V3 — so no `enum` is pinned here; the live list is the
# validation truth (W-SYS-013). Optional, so a NEW ROW rather than a reconcile only
# because `additionalProperties: False` makes v2 refuse the key: a device still on
# v2 keeps filing valid v2 records, and adopts v3 on its next schema pull.
MOB02_SCREENING_V3 = {
    **MOB02_SCREENING_V2,
    "properties": {
        **MOB02_SCREENING_V2["properties"],
        "discipline": {"type": "string", "description": "disciplines item code — the field of study behind the qualification."},
    },
}

# v2 — road access is a yes/no answer.
#
# v1 pinned five codes describing *how* a community is reached; the question the
# programme actually asks is whether it is reachable by road at all. The enum
# narrows to the shared `yes_no` codes and MOB04_RENDER_V2 rebinds the field to
# that list, so the two halves still name the same codes.
#
# A NEW ROW, not a reconcile, and the distinction is load-bearing here in a way
# it was not for MOB-02 v2: narrowing an enum makes previously-valid payloads
# invalid, and a `dry_season_only` already captured must keep validating against
# the version it was captured under (P-QA-5). Reconciling v1 in place would have
# retro-invalidated it.
MOB04_COMMUNITY_V2 = {
    **MOB04_COMMUNITY_SCHEMA,
    "properties": {
        **MOB04_COMMUNITY_SCHEMA["properties"],
        "road_accessibility": {
            "type": "string",
            "enum": ["yes", "no"],
            "description": "Whether the community is reachable by road.",
        },
    },
}

# MON-04 v2 — the session says which activity it is an attendance sheet *for*.
#
# v1's `activity_title` was the only answer to that question, so a session was tied
# to an activity by inference: same community, overlapping dates, similar words. That
# was tolerable for REP-05's GESI figures and not tolerable for REP-03, which pays
# people against a specific sheet. `activity_source_kind` is required from v2 on;
# `activity_source_id` is required only for the two planned sources and is cleared by
# skip logic for the third, exactly as in REP-05 (rendering contract §6). v1 stays
# published and every payload captured under it still validates against it (P-QA-5),
# reading as `unplanned` on the server.
MON04_ATTENDANCE_V2 = {
    **MON04_ATTENDANCE,
    "properties": {
        **MON04_ATTENDANCE["properties"],
        "activity_source_kind": {"type": "string", "enum": ["action_plan", "transition_roadmap", "unplanned"]},
        "activity_source_id": {"type": "string", "description": "tracker row_id (MON-01 for action_plan, MON-03 for transition_roadmap)"},
    },
    "required": ["activity_title", "activity_source_kind"],
}

# code → {version: document} for every version after v1, oldest first.
SCHEMA_REVISIONS: dict[str, dict[int, dict]] = {
    "mob02_screening": {2: MOB02_SCREENING_V2, 3: MOB02_SCREENING_V3},
    "mob04_community": {2: MOB04_COMMUNITY_V2},
    "mon04_attendance": {2: MON04_ATTENDANCE_V2},
    "rep07_tally": {2: REP07_TALLY_V2},
    "rep06_noncompliance": {2: REP06_NONCOMPLIANCE_V2},
}

# MOB-08 — one Action Plan activity, captured in the field (W-MOB08-040).
#
# Deliberately one activity, not the grid: a field worker is adding *an activity*,
# not maintaining a ten-column plan, and a whole-grid capture would make the handset
# a second writer racing the web over the same rows. The payload is one ACTION_ROW
# (mobilization.plan_schemas) plus the community, and on approval it is appended to
# the community's plan. `timeline` stays free text — MOB-08 carries a timeline, not
# dates; MON-01's start/end dates are the dated fields and seed blank by design.
MOB08_ACTIVITY = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "type": "object",
    "title": "Action Plan",
    "properties": {
        "community": {"type": "string", "description": "community id"},
        "activity": {"type": "string", "minLength": 1},
        "objective": {"type": "string"},
        "responsible_person_team": {"type": "string"},
        "resources_needed": {"type": "string"},
        "partners_stakeholders": {"type": "string"},
        "timeline": {"type": "string"},
        "expected_outcome": {"type": "string"},
        "key_indicators": {"type": "string"},
        "status": {"type": "string", "enum": ["planned", "ongoing", "completed"]},
        "mov": {"type": "string"},
    },
    "required": ["community", "activity"],
    "additionalProperties": False,
}

# MOB-18 — one Transition Road Map activity, captured in the field (W-MOB18-020).
#
# The same shape and the same reasoning as MOB08_ACTIVITY above: the roadmap is a
# web-owned grid, and a handset adds *an activity* to it rather than authoring the
# plan. On approval it is appended to the community's roadmap.
#
# Two differences from MOB-08, both consequences of what the roadmap holds:
#
# * **No `status`.** MOB-08's status feeds MON-01's seeded rows; a roadmap row has no
#   status column at all (`plan_schemas.TRANSITION_ROW`), and MON-03 seeds every row
#   `planned` on its own. There is nothing for a field worker to answer here, and
#   `plan_schemas.PLAN_OPTION_LISTS` has no `"transition"` entry to answer it from.
# * **`timeline` is a `date_range` object, not free text.** The roadmap's timeline is
#   a month range — the plan row carries `timeline_start`/`timeline_end` as `YYYY-MM`
#   and the web grid renders two `month` inputs. One object property keeps that one
#   answer in one control; `materialize_transition_roadmap_activity` splits it back
#   into the plan's two columns, which is the only place the two shapes meet.
MOB18_ACTIVITY = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "type": "object",
    "title": "Transition Roadmap",
    "properties": {
        "community": {"type": "string", "description": "community id"},
        "activity": {"type": "string", "minLength": 1},
        "description_of_action": {"type": "string"},
        "transition_milestone": {"type": "string"},
        "responsible_persons_team": {"type": "string"},
        "timeline": {
            "type": "object",
            "properties": {
                "start": {"type": "string", "pattern": "^$|^[0-9]{4}-[0-9]{2}$"},
                "end": {"type": "string", "pattern": "^$|^[0-9]{4}-[0-9]{2}$"},
            },
            "additionalProperties": False,
        },
    },
    "required": ["community", "activity"],
    "additionalProperties": False,
}

# --------------------------------------------------------------------------- #
# REP-01 / REP-02 / REP-05 — the three narrative reports a field officer files from
# the handset (eHA "Reporting Component" workbook; W-REP-008, M-REP-005..007).
#
# These are *not* materialized into typed rows on approval like the plan tools
# above. On ingest each one becomes a Reports Studio `ReportInstance`
# (`reporting.ingest`), where it is compared with the facts, edited, commented on
# and approved — the submission itself only ever records that verdict (sync
# contract §7.12). Two consequences for the shapes below:
#
# * **Prose is prose.** Every narrative block is a plain string; the numeric
#   post-check runs over it on the web exactly as it does over typed text, so a
#   figure the facts cannot support becomes a flag for the reviewer, not a
#   rejection on push.
# * **`additionalProperties: True`.** A v1.x that adds a key must not invalidate a
#   report already queued on a handset (the REP-07 / MON-02 precedent).
#
# `prepared_by` is deliberately absent from REP-01: it is the session user
# (`Submission.created_by`), and asking the worker to type their own name invites
# the misspelling the server already knows how to avoid. Photos are absent from all
# three in v1 — the handset renders `photo` as a deferred tile and the sync envelope
# carries no media, so evidence is *named* here and attached on the web.
_PROSE = {"type": "string"}
_NAIRA = {"type": "integer", "minimum": 0}
_ISO_DATE = "^$|^[0-9]{4}-[0-9]{2}-[0-9]{2}$"
_DATE_RANGE = {
    "type": "object",
    "properties": {"start": {"type": "string", "pattern": _ISO_DATE}, "end": {"type": "string", "pattern": _ISO_DATE}},
    "additionalProperties": False,
}

# REP-01 — Weekly Reporting Template. `period` is one ISO week captured as its
# Monday and Sunday (rendering appearance `week`), so the server sees an ordinary
# date range. `community` is optional: a weekly report is a project-level document
# and "Locations covered" is the workbook's own free-text answer to "where".
REP01_WEEKLY = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "type": "object",
    "title": "Weekly Field Report",
    "properties": {
        "community": {"type": "string", "description": "community id (optional — a weekly report is project-level)"},
        "period": {**_DATE_RANGE, "required": ["start", "end"]},
        "locations_covered": _PROSE,
        "summary_of_activities": {"type": "string", "minLength": 1},
        "planned_target": _PROSE,
        "target_achieved": _PROSE,
        "community_feedback": _PROSE,
        "successes": _PROSE,
        "mov": _PROSE,
        "challenges": _PROSE,
        "recommendations_next_week": _PROSE,
    },
    "required": ["period", "summary_of_activities"],
    "additionalProperties": True,
}

# REP-02 — Monthly Narrative Report Template. Ten numbered sections in the
# workbook; the program name is the project, the submission date is `captured_at`,
# and the sign-off is a name/role/date block — never a signature image (W-REP-004,
# the phase-20 decision). The activities and performance grids are the worker's
# own rows (`field_grids` on the web), not prefilled ones.
REP02_MONTHLY = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "type": "object",
    "title": "Monthly Narrative Report",
    "properties": {
        "community": {"type": "string", "description": "community id (optional — a monthly report is project-level)"},
        "basic_info": {
            "type": "object",
            "properties": {
                "reporting_month": {"type": "string", "pattern": "^[0-9]{4}-[0-9]{2}$"},
                "location": _PROSE,
                "prepared_by_name": _PROSE,
                "prepared_by_role": _PROSE,
            },
            "required": ["reporting_month"],
            "additionalProperties": True,
        },
        "introduction": {"type": "string", "minLength": 1},
        "activities": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "activity": {"type": "string", "minLength": 1},
                    "date": {"type": "string", "pattern": _ISO_DATE},
                    "location": _PROSE,
                    "participants": {"type": "integer", "minimum": 0},
                    "description": _PROSE,
                },
                "required": ["activity"],
                "additionalProperties": True,
            },
        },
        "program_performance": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"indicator": {"type": "string", "minLength": 1}, "target": _PROSE, "achieved": _PROSE},
                "required": ["indicator"],
                "additionalProperties": True,
            },
        },
        "program_performance_notes": _PROSE,
        "outcomes": _PROSE,
        "challenges": _PROSE,
        "lessons_learned": _PROSE,
        "recommendations_next_steps": _PROSE,
        "photos_materials": _PROSE,
        "sign_off": {
            "type": "object",
            "properties": {"name": _PROSE, "role": _PROSE, "date": {"type": "string", "pattern": _ISO_DATE}},
            "additionalProperties": True,
        },
    },
    "required": ["basic_info", "introduction"],
    "additionalProperties": True,
}

# REP-05 — Activity Reporting Template. The activity comes from the community's
# Action Plan (a MON-01 tracker row), its Transition Road Map (a MON-03 row), or
# nowhere (`unplanned`); `activity_source_id` is the tracker `row_id` for the first
# two and is cleared by skip logic for the third. `community` is required — every
# planned activity belongs to one, and LGA/ward are derived from it on the server
# rather than typed twice. The GESI `total` is device-computed by the shared rule
# `rep05_gesi_total_v1` and re-derived on the web (never trusted as truth).
REP05_ACTIVITY = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "type": "object",
    "title": "Activity Report",
    "properties": {
        "community": {"type": "string", "description": "community id"},
        "activity_source_kind": {"type": "string", "enum": ["action_plan", "transition_roadmap", "unplanned"]},
        "activity_source_id": {"type": "string", "description": "tracker row_id (MON-01 for action_plan, MON-03 for transition_roadmap)"},
        "activity_title": {"type": "string", "minLength": 1},
        "start_date": {"type": "string", "pattern": _ISO_DATE},
        "end_date": {"type": "string", "pattern": _ISO_DATE},
        "amount_budgeted": _NAIRA,
        "amount_spent": _NAIRA,
        "activity_status": {"type": "string", "enum": ["planned", "ongoing", "completed"]},
        "reporting_period": _DATE_RANGE,
        "intro_overview": _PROSE,
        "activity_brief": _PROSE,
        "results_accomplishments": _PROSE,
        "challenges_mitigation": _PROSE,
        "lessons_recommendations": _PROSE,
        "gesi": {
            "type": "object",
            "properties": {
                "non_disability_male": _NAIRA,
                "non_disability_female": _NAIRA,
                "disability_male": _NAIRA,
                "disability_female": _NAIRA,
                "total": _NAIRA,
            },
            "additionalProperties": True,
        },
        "unintended_outcomes": _PROSE,
        "next_steps": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"activity": {"type": "string", "minLength": 1}, "dri": _PROSE, "timeline": _PROSE},
                "required": ["activity"],
                "additionalProperties": True,
            },
        },
    },
    "required": ["community", "activity_source_kind", "activity_title"],
    "additionalProperties": True,
}

# REP-03 — one payment sheet, captured in the field (W-REP-013, M-REP-008).
#
# The activity header is MON-04 v2's, deliberately: the sheet is validated against
# the attendance for the *same* activity, so the two must name it identically. A
# NUBAN is exactly ten digits and the pattern says so, but the account fields are
# not `required` here — a worker may hand in who was paid and how much and leave
# finance to complete the bank details, which is how the web tool already works.
#
# `payees` needs at least one row: a payment sheet with nobody on it is not a record
# of anything, and the ingest handler refuses it with a message rather than creating
# an empty sheet somebody has to notice.
REP03_PAYMENT = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "type": "object",
    "title": "Payment Sheet",
    "properties": {
        "community": {"type": "string", "description": "community id"},
        "activity_source_kind": {"type": "string", "enum": ["action_plan", "transition_roadmap", "unplanned"]},
        "activity_source_id": {"type": "string", "description": "tracker row_id (MON-01 for action_plan, MON-03 for transition_roadmap)"},
        "activity_title": {"type": "string", "minLength": 1},
        "activity_location": {"type": "string"},
        "activity_start": {"type": "string", "pattern": _ISO_DATE},
        "activity_end": {"type": "string", "pattern": _ISO_DATE},
        "payees": {
            "type": "array",
            "minItems": 1,
            "items": {
                "type": "object",
                "properties": {
                    "full_name": {"type": "string", "minLength": 1},
                    "designation": {"type": "string"},
                    "phone": {"type": "string"},
                    "account_name": {"type": "string"},
                    "account_number": {"type": "string", "pattern": "^$|^[0-9]{10}$"},
                    "bank_name": {"type": "string"},
                    "amount": _NAIRA,
                    "signature_present": {"type": "boolean"},
                },
                "required": ["full_name"],
                "additionalProperties": True,
            },
        },
    },
    "required": ["community", "activity_source_kind", "activity_title", "payees"],
    "additionalProperties": True,
}

SCHEMAS = {
    "mob02_screening": ("Core Competency Screening Tool for Community Mobilizers", "mobilization", MOB02_SCREENING),
    "rep06_noncompliance": ("Non-Compliance / Child-Absent Redo Form", "monitoring", REP06_NONCOMPLIANCE),
    "rep07_tally": ("House-to-House Tally Sheet (OPV)", "monitoring", REP07_TALLY),
    "mon01_row_update": ("Implementation Tracker Row Update", "monitoring", MON01_ROW_UPDATE),
    "mon03_row_update": ("Transition Tracker Row Update", "monitoring", MON03_ROW_UPDATE),
    "mon02_supervision": ("Monitoring & Supervision Checklist", "monitoring", MON02_SUPERVISION),
    "mon04_attendance": ("Attendance Session", "monitoring", MON04_ATTENDANCE),
    "mob04_community": ("Community Mapping Tool", "mobilization", MOB04_COMMUNITY_SCHEMA),
    "mob05_stakeholder": ("Stakeholder Identification and Mapping Tool", "mobilization", MOB05_STAKEHOLDER),
    "mob07_resource": ("Community Resource Mapping template", "mobilization", MOB07_RESOURCE),
    "mob09_needs": ("Community Needs Assessment Tool", "mobilization", MOB09_NEEDS),
    "mob10_prioritization": ("Community Needs Prioritization Tool", "mobilization", MOB10_PRIORITIZATION),
    "mob11_problem_tree": ("Problem Tree Analysis", "mobilization", MOB11_PROBLEM_TREE),
    "mob12_problem_analysis": ("Community Problem Analysis template", "mobilization", MOB12_PROBLEM_ANALYSIS),
    "mob08_activity": ("Action Plan", "mobilization", MOB08_ACTIVITY),
    "mob18_activity": ("Transition Roadmap", "mobilization", MOB18_ACTIVITY),
    "rep01_weekly": ("Weekly Field Report", "reporting", REP01_WEEKLY),
    "rep02_monthly": ("Monthly Narrative Report", "reporting", REP02_MONTHLY),
    "rep05_activity": ("Activity Report", "reporting", REP05_ACTIVITY),
    "rep03_payment": ("Payment Sheet", "reporting", REP03_PAYMENT),
    "mob13_day_plan": ("Detailed Implementation Plan — Day Plan", "mobilization", MOB13_DAY_PLAN),
    "mob13_day_outcome": ("Day Plan Outcome", "mobilization", MOB13_DAY_OUTCOME),
}


def build_documents() -> dict[tuple[str, int], tuple]:
    """(code, version) → (title, category, document) with the rendering-contract
    block attached (P-ADR-004). The assembled documents are what gets published,
    shipped on /sync/schemas, and pinned by the golden corpus."""
    out: dict[tuple[str, int], tuple] = {}
    for code, (title, category, schema) in SCHEMAS.items():
        renders = RENDER_REVISIONS.get(code, {})
        for version, body in [(1, schema), *sorted(SCHEMA_REVISIONS.get(code, {}).items())]:
            document = dict(body)
            # Every version carries a render block — its own where the revision
            # changed how the form is presented (mob04 v2's yes/no road access),
            # otherwise v1's, because a schema-only revision keeps the same
            # presentation. Either way the contract id does not move: both are
            # rendering-v1 documents.
            document["render"] = renders.get(version, RENDERS[code])
            out[(code, version)] = (title, category, _unpin_bound_options(document))
    return out


def _unpin_bound_options(document: dict) -> dict:
    """Strip the JSON-Schema `enum` from every property bound to an option list.

    The option list is the validation truth for those codes, not a copy frozen into
    a published document (W-SYS-013). It has to be, because the whole point of an
    admin-editable vocabulary is that it changes after the schema was published —
    and a pinned enum made that impossible in both directions: a code the admin
    added was dropped by the renderer (`option_catalog.choicesFor`) and refused by
    `FormsEngineService.validate`, while a code they retired was *re-appended* from
    the enum with a machine-humanised label. Codes are now checked against live
    refdata; see `forms_engine.bound_options`.

    Done here, over the assembled document, rather than by deleting 44 literals: the
    bindings live in the render block, so deriving the strip from them means a future
    document cannot reintroduce the coupling by pinning an enum next to an
    `option_list` binding. `rendering.validate_render` refuses one anyway — this is
    the belt to that braces.

    Only the `enum` goes. `type`, `minItems` and the rest stay: the shape is still
    the schema's business, and only the vocabulary moved.
    """
    sections = (document.get("render") or {}).get("sections") or []
    fields = [f for section in sections for f in (section.get("fields") or []) if isinstance(f, dict)]
    properties = document.get("properties") or {}
    stripped = _unpin_level(fields, properties)
    return document if stripped is properties else {**document, "properties": stripped}


def _unpin_level(fields: list, properties: dict) -> dict:
    """Walk one render scope against the matching schema scope.

    The two trees have to be walked together, because a bound field's enum sits
    wherever its scope does: a repeatable group's children live under
    `properties[key]["items"]["properties"]`, and six of the bindings are exactly
    there (`structures[].structure_type`, `influencers[].influence_level`,
    `attendees[].sex`, …). A shallow pass over top-level `properties` misses all of
    them, which is how this was first written and how the invariant test caught it.
    """
    if not isinstance(properties, dict):
        return properties

    out = dict(properties)
    changed = False
    for field in fields or []:
        if not isinstance(field, dict) or not field.get("id"):
            continue
        key = field.get("property", field.get("id"))
        schema = out.get(key)
        if not isinstance(schema, dict):
            continue
        widget = field.get("widget")
        children = field.get("fields") or []

        # Only descend where a property scope actually exists, and compare against
        # that same object. `schema.get("properties") or {}` would mint a fresh dict
        # each time, so the identity check always said "changed" and a free-form
        # object scope — MOB-09's `sections`, which declares no `properties` — had an
        # empty one injected, after which `validate_render` called every child of it
        # an UNKNOWN_FIELD. The publication gate caught it; the comparison is the fix.
        if widget == "group":
            child_props = schema.get("properties")
            if isinstance(child_props, dict):
                nested = _unpin_level(children, child_props)
                if nested is not child_props:
                    out[key] = {**schema, "properties": nested}
                    changed = True
            continue
        if widget == "repeatable_group":
            items = schema.get("items")
            child_props = items.get("properties") if isinstance(items, dict) else None
            if isinstance(child_props, dict):
                nested = _unpin_level(children, child_props)
                if nested is not child_props:
                    out[key] = {**schema, "items": {**items, "properties": nested}}
                    changed = True
            continue

        if ((field.get("options") or {}).get("source")) != "option_list":
            continue
        # Only the `enum` goes — `type`, `minItems` and the rest are still the
        # schema's business; only the vocabulary moved.
        pruned = {k: v for k, v in schema.items() if k != "enum"}
        items = pruned.get("items")
        if isinstance(items, dict) and "enum" in items:
            pruned["items"] = {k: v for k, v in items.items() if k != "enum"}
        if pruned != schema:
            out[key] = pruned
            changed = True

    return out if changed else properties


class Command(BaseCommand):
    help = "Seed + publish v1 form schemas for the mobile-captured tools. Idempotent."

    @transaction.atomic
    def handle(self, *args, **options):
        from refdata.services import option_list_codes

        documents = build_documents()
        # The option lists are the validation truth for every bound field's codes
        # now (W-SYS-013), so a schema cannot meaningfully publish ahead of them:
        # `_bound_option_errors` fails closed, and a document whose list is absent
        # would reject every answer to that field. Seeding them first makes the
        # dependency explicit instead of a setup step each caller has to remember.
        call_command("seed_option_lists", verbosity=0)
        # Publication gate (P-ADR-004): nothing render-invalid may seed.
        known_lists = option_list_codes()
        for (code, version), (_title, _category, document) in documents.items():
            check = validate_render(document, known_option_lists=known_lists or None)
            if not check["success"]:
                details = "; ".join(f"{e['path']}: {e['code']} {e['message']}" for e in check["errors"])
                raise CommandError(f"Schema '{code}' v{version} violates the rendering contract: {details}")

        created_count = 0
        reconciled = 0
        for (code, version), (title, category, document) in documents.items():
            existing = FormSchema.objects.filter(code=code, version=version).first()
            if existing is None:
                FormSchema.objects.create(code=code, version=version, title=title, category=category, document=document, published_at=timezone.now())
                created_count += 1
                continue
            # Title/category are freely mutable via save(); the document is guarded
            # as immutable once published. A phase that finalises a previously
            # skeleton schema legitimately changes v1's document during development
            # (no production submissions are bound to the placeholder), so reconcile
            # it with a queryset .update() that deliberately bypasses the save() guard.
            if existing.document != document:
                # `updated_at` is set explicitly because `.update()` bypasses
                # `auto_now` — and that field is the /sync/schemas delta key
                # (`list_schemas_delta` orders and filters on it). Without this the
                # reconcile is invisible to every handset whose cursor is already
                # past the old timestamp: the row changes, the stream never mentions
                # it, and devices render the superseded document for ever while the
                # server insists it published. Found on the dev instance 2026-08-07,
                # where mob04's document was rewritten and `updated_at` still read a
                # week earlier.
                FormSchema.objects.filter(pk=existing.pk).update(
                    document=document, title=title, category=category,
                    published_at=timezone.now(), updated_at=timezone.now(),
                )
                reconciled += 1
            else:
                existing.title = title
                existing.category = category
                existing.save(update_fields=["title", "category"])
        versions = ", ".join(f"{code} v{version}" for (code, version) in documents if version > 1) or "v1 only"
        self.stdout.write(self.style.SUCCESS(f"Form schemas: {FormSchema.objects.count()} total (+{created_count} new, {reconciled} reconciled). Beyond v1: {versions}."))
