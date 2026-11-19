"""
Rendering-contract blocks for the seeded tool schemas (P-ADR-004, contract v1).

One `render` block per tool, attached to its JSON Schema by seed_form_schemas
(`document = {**SCHEMA, "render": RENDERS[code]}`). The JSON Schema remains the
validation truth; these blocks are the presentation truth (sections, ordering,
widgets, bilingual labels, option sources, skip logic) consumed by the Flutter
renderer and the web preview. Consistency between the two halves is enforced by
rendering.validate_render at publish/seed time and pinned by the golden corpus
(tests/golden/rendering/) shared with the mobile repo.

Hausa labels ship EMPTY pending eHA translation (renderers fall back to en;
the validator's UNTRANSLATED warnings track coverage). Option labels are never
duplicated here — `option_list` sources resolve bilingual labels from the
refdata reference stream (M-SYS-040).
"""


def _L(en: str) -> dict:
    return {"en": en, "ha": ""}


def _f(fid: str, widget: str, en: str, **kw) -> dict:
    field = {"id": fid, "widget": widget, "label": _L(en)}
    if "help" in kw:
        kw["help"] = _L(kw["help"])
    field.update(kw)
    return field


def _sec(sid: str, en: str, fields: list, **kw) -> dict:
    section = {"id": sid, "label": _L(en), "fields": fields}
    section.update(kw)
    return section


def _ol(code: str) -> dict:
    return {"source": "option_list", "code": code}


def _ref(entity: str, **kw) -> dict:
    options = {"source": "reference", "entity": entity}
    options.update(kw)
    return options


# --------------------------------------------------------------------------- #
# MOB-02 — Core Competency Screening (wizard, 9 steps A–I; M-MOB02-010)
# --------------------------------------------------------------------------- #
MOB02_RENDER = {
    "contract": "rendering-v1",
    "tool": "MOB-02",
    "title": _L("Competency Screening"),
    "mode": "wizard",
    "sections": [
        _sec("bio_data", "Bio-data", [
            _f("name", "text", "Full name"),
            _f("email", "email", "Email", keyboard="email"),
            _f("phone", "phone", "Phone number", keyboard="phone", help="11-digit Nigerian number"),
            _f("date_of_birth", "date", "Date of birth"),
            _f("residential_address", "longtext", "Residential address"),
        ], pictogram="person"),
        _sec("location", "Location / base", [
            _f("state", "reference", "State", options=_ref("state")),
            _f("lga", "reference", "LGA", options=_ref("lga", parent_field="state")),
            _f("ward", "reference", "Ward", options=_ref("ward", parent_field="lga")),
            _f("settlement", "reference", "Settlement", options=_ref("settlement", parent_field="ward")),
            _f("settlement_name", "text", "Settlement name", help="If the settlement is not in the list"),
        ], pictogram="map_pin"),
        _sec("qualification", "Qualification", [
            _f("qualifications", "select_multi", "Highest qualifications", appearance="tiles", options=_ol("qualifications")),
        ], pictogram="certificate"),
        _sec("trainings", "Trainings attended", [
            _f("trainings", "select_multi", "Trainings attended", appearance="tiles", options=_ol("trainings")),
        ], pictogram="training"),
        _sec("languages", "Languages", [
            _f("languages", "select_multi", "Languages spoken", appearance="tiles", options=_ol("languages_spoken")),
        ], pictogram="speech"),
        _sec("core_skills", "Core skills", [
            _f("core_skills", "select_multi", "Core skills", appearance="tiles", options=_ol("core_skills")),
        ], pictogram="skills"),
        _sec("it_skills", "IT skills", [
            _f("it_skills", "select_multi", "IT skills", appearance="tiles", options=_ol("it_skills")),
        ], pictogram="computer"),
        _sec("applications", "Data applications", [
            _f("applications", "select_multi", "Data applications used", appearance="tiles", options=_ol("data_applications")),
        ], pictogram="app"),
        _sec("experience", "Experience", [
            _f("experience_band", "select_one", "Years of experience", appearance="segmented", options=_ol("experience_band")),
        ], pictogram="clock"),
    ],
    "hidden": ["details"],
}

# --------------------------------------------------------------------------- #
# MOB-04 — Community Mapping (sectioned, 7 sections; FULL ENCODING replaces the
# permissive skeleton — this is the anchor-entity capture form, FR-M-010)
# --------------------------------------------------------------------------- #
MOB04_COMMUNITY_SCHEMA = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "type": "object",
    "title": "Community Mapping Tool",
    "properties": {
        # Community profile
        "state": {"type": "string"},
        "lga": {"type": "string"},
        "ward": {"type": "string"},
        "settlement": {"type": "string"},
        "settlement_name": {"type": "string", "minLength": 1},
        "estimated_population": {"type": "integer", "minimum": 0},
        "accessibility_status": {"type": "string", "enum": ["hard_to_reach", "easy_access", "accessible", "riverine"]},
        # A code, not prose. v1 asked for any non-empty string, so the column
        # filled with "Stable", "stable", "fairly calm", "TENSE BUT OK" — none of
        # which a dashboard can count or a supervisor can filter. Same treatment
        # as accessibility_status above: the enum is the validation truth and the
        # `security_situation` option list carries the labels the worker reads.
        "security_situation": {"type": "string", "enum": ["stable", "tense", "conflict_prone", "inaccessible"]},
        "location": {
            "type": "object",
            "properties": {"lat": {"type": "number"}, "lng": {"type": "number"}, "accuracy_m": {"type": "number"}, "captured_at": {"type": "string"}},
        },
        # Key structures & institutions
        "structures": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "structure_type": {
                        "type": "string",
                        "enum": ["health_facilities", "traditional_institutions", "religious_institution", "security_agent_vigilante_group", "schools", "markets_and_days", "financial_institutions"],
                    },
                    "description": {"type": "string"},
                    "functional": {"type": "boolean"},
                    "location": {"type": "string"},
                },
                "required": ["structure_type"],
            },
        },
        # Accessibility & transport.
        #
        # Both were free text until 2026-08-11. Prose cannot be counted, filtered
        # or mapped, and it cannot be relabelled into Hausa — a worker typing
        # "motorbike", "Motorbike only" and "okada" produced three answers a
        # dashboard reads as three different things. `transport_type` was already
        # seeded and bound to no document; `road_accessibility` is a new list.
        "road_accessibility": {
            "type": "string",
            "enum": ["all_season", "dry_season_only", "footpath_only", "waterway", "no_access"],
        },
        # Multi, because a community is usually reachable more than one way —
        # which is what the old help text ("Motorbike, vehicle, boat, foot…")
        # was asking for in prose.
        "transport_means": {
            "type": "array",
            "items": {
                "type": "string",
                "enum": ["walk", "motorcycle", "car", "keke_napep", "jeep", "boat"],
            },
            "uniqueItems": True,
        },
        # Catchment area
        "nearby_communities": {"type": "string"},
        # Gatekeepers & influencers
        "influencers": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "name": {"type": "string", "minLength": 1},
                    "title_role": {"type": "string"},
                    "contact": {"type": "string"},
                    "influence_level": {"type": "string", "enum": ["high_influence", "low_influence"]},
                },
                "required": ["name"],
            },
        },
        # CBOs, FBOs & volunteers
        "organizations": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "org_name": {"type": "string", "minLength": 1},
                    "org_type": {"type": "string", "enum": ["cbo", "fbo"]},
                    "active": {"type": "boolean"},
                },
                "required": ["org_name"],
            },
        },
        "volunteer_count": {"type": "integer", "minimum": 0},
        # Community priority needs — per-sector key issues.
        "priority_needs": {
            "type": "object",
            "properties": {
                "health": {"type": "string"}, "education": {"type": "string"}, "wash": {"type": "string"},
                "livelihoods": {"type": "string"}, "protection": {"type": "string"}, "others": {"type": "string"},
            },
        },
    },
    "required": ["state", "lga", "ward", "settlement_name", "accessibility_status", "security_situation"],
    "additionalProperties": False,
}

MOB04_RENDER = {
    "contract": "rendering-v1",
    "tool": "MOB-04",
    "title": _L("Community Mapping"),
    "mode": "sectioned",
    "sections": [
        _sec("profile", "Community profile", [
            _f("state", "reference", "State", options=_ref("state")),
            _f("lga", "reference", "LGA", options=_ref("lga", parent_field="state")),
            _f("ward", "reference", "Ward", options=_ref("ward", parent_field="lga")),
            _f("settlement", "reference", "Existing settlement", options=_ref("settlement", parent_field="ward"), help="Pick if already registered"),
            # "Community name", not "Settlement name": this field holds the name of
            # the community being mapped — it is `Community.__str__`, the list's sort
            # key and half the duplicate key (project + ward + this). The settlement
            # above is a different thing, an optional link into registered geography,
            # and labelling both "settlement" asked a worker to type the same word
            # twice for two unrelated purposes. Property id unchanged: the wire
            # format, the column and every export stay as they are.
            _f("settlement_name", "text", "Community name"),
            _f("estimated_population", "integer", "Estimated population", keyboard="numeric", constraints={"min": 0}),
            _f("accessibility_status", "select_one", "Accessibility", appearance="tiles", options=_ol("accessibility_status")),
            _f("security_situation", "select_one", "Security situation", appearance="tiles", options=_ol("security_situation")),
            _f("location", "geo_point", "GPS location", constraints={"accuracy_m": 50}),
        ], pictogram="village"),
        _sec("structures", "Key structures & institutions", [
            _f("structures", "repeatable_group", "Structures", appearance="card_list", item_label_field="description", fields=[
                _f("structure_type", "select_one", "Structure type", appearance="dropdown", options=_ol("structure_type")),
                _f("description", "text", "Description"),
                _f("functional", "yes_no", "Functional?"),
                _f("location", "text", "Location"),
            ]),
        ], pictogram="building"),
        _sec("transport", "Accessibility & transport", [
            # Tiles rather than a dropdown: five and six options respectively, and
            # a worker standing in a community answers these with a thumb.
            _f("road_accessibility", "select_one", "Road accessibility", appearance="tiles", options=_ol("road_accessibility")),
            # The help text is gone with the free text — the options say what the
            # examples used to have to.
            _f("transport_means", "select_multi", "Means of transport", appearance="tiles", options=_ol("transport_type")),
        ], pictogram="road"),
        _sec("catchment", "Catchment area", [
            _f("nearby_communities", "longtext", "Nearby communities"),
        ], pictogram="map"),
        _sec("influencers", "Gatekeepers & influencers", [
            _f("influencers", "repeatable_group", "Influencers", appearance="card_list", item_label_field="name", fields=[
                _f("name", "text", "Name"),
                _f("title_role", "text", "Title / role"),
                _f("contact", "phone", "Contact", keyboard="phone"),
                _f("influence_level", "select_one", "Influence level", appearance="segmented", options=_ol("influencer_influence_level")),
            ]),
        ], pictogram="leader"),
        _sec("organizations", "CBOs, FBOs & volunteers", [
            _f("organizations", "repeatable_group", "Organizations", appearance="card_list", item_label_field="org_name", fields=[
                _f("org_name", "text", "Organization name"),
                _f("org_type", "select_one", "Type", appearance="segmented", options=_ol("community_org_type")),
                _f("active", "yes_no", "Active?"),
            ]),
            _f("volunteer_count", "integer", "Number of volunteers", keyboard="numeric", constraints={"min": 0}),
        ], pictogram="group"),
        _sec("needs", "Community priority needs", [
            _f("priority_needs", "group", "Key issues per sector", fields=[
                _f("health", "longtext", "Health"),
                _f("education", "longtext", "Education"),
                _f("wash", "longtext", "WASH"),
                _f("livelihoods", "longtext", "Livelihoods"),
                _f("protection", "longtext", "Protection"),
                _f("others", "longtext", "Others"),
            ]),
        ], pictogram="needs"),
    ],
    "hidden": [],
}

# --------------------------------------------------------------------------- #
# MOB-05 — Stakeholder Identification & Mapping (form; live quadrant is app
# behaviour — the quadrant itself is server-derived, not in the payload)
# --------------------------------------------------------------------------- #
MOB05_RENDER = {
    "contract": "rendering-v1",
    "tool": "MOB-05",
    "title": _L("Stakeholder Mapping"),
    "mode": "form",
    "sections": [
        _sec("stakeholder", "Stakeholder", [
            _f("community", "reference", "Community", options=_ref("community")),
            _f("name", "text", "Name"),
            _f("sex", "select_one", "Sex", appearance="segmented", options=_ol("sex")),
            _f("age_category", "select_one", "Age category", appearance="dropdown", options=_ol("age_category")),
            _f("title_designation", "text", "Title / designation"),
            _f("role_in_community", "text", "Role in community"),
            _f("contact", "phone", "Contact", keyboard="phone"),
            _f("is_primary", "yes_no", "Primary stakeholder?"),
            _f("is_secondary", "yes_no", "Secondary stakeholder?"),
            _f("is_key", "yes_no", "Key stakeholder?"),
            _f("influence_level", "select_one", "Influence", appearance="segmented", options=_ol("influence_level")),
            _f("interest_level", "select_one", "Interest", appearance="segmented", options=_ol("interest_level")),
            _f("reason", "longtext", "Reason", help="Why key / influential / interested"),
            _f("engagement_strategy", "select_multi", "Engagement strategy", appearance="tiles", options=_ol("engagement_strategy")),
            _f("notes", "longtext", "Notes"),
        ], pictogram="stakeholder"),
    ],
    "hidden": [],
}

# --------------------------------------------------------------------------- #
# MOB-07 — Community Resource Mapping (form + repeatable card list)
# --------------------------------------------------------------------------- #
MOB07_RENDER = {
    "contract": "rendering-v1",
    "tool": "MOB-07",
    "title": _L("Resource Mapping"),
    "mode": "form",
    "sections": [
        _sec("resources", "Community resources", [
            _f("community", "reference", "Community", options=_ref("community")),
            _f("completed_by", "text", "Completed by"),
            _f("resources", "repeatable_group", "Resources", appearance="card_list", item_label_field="resource_type_name", fields=[
                _f("resource_type_name", "text", "Resource type / name"),
                _f("available", "yes_no", "Available?"),
                _f("description", "longtext", "Description"),
                _f("status", "select_one", "Status", appearance="segmented", options=_ol("resource_functional_status")),
                _f("location", "text", "Location"),
                _f("owned_managed_by", "text", "Owned / managed by"),
                _f("utilization_plan", "longtext", "Utilization plan"),
            ]),
        ], pictogram="resources"),
    ],
    "hidden": [],
}

# --------------------------------------------------------------------------- #
# MOB-09 — Needs Assessment (sectioned A–H). The payload's `sections` property
# is ONE flat object of indicator answers (mobilization/scoring.py reads it
# flat); the A–F capture sections each bind a slice of it via group fields
# sharing `property: "sections"`. Section H is device-computed (shared rule
# needs_scoring_v1 — the scoring constants ride the reference stream).
# --------------------------------------------------------------------------- #


def _yn(fid: str, en: str) -> dict:
    return _f(fid, "yes_no", en)


MOB09_RENDER = {
    "contract": "rendering-v1",
    "tool": "MOB-09",
    "title": _L("Needs Assessment"),
    "mode": "sectioned",
    "sections": [
        _sec("context", "Community & demographics", [
            _f("community", "reference", "Community", options=_ref("community")),
            _f("sections_demographics", "group", "Demographics", property="sections", fields=[
                _f("estimated_population", "integer", "Estimated population", keyboard="numeric"),
                _f("vulnerable_households", "integer", "Vulnerable households", keyboard="numeric"),
            ]),
        ], pictogram="village"),
        _sec("health", "Health", [
            _f("sections_health", "group", "Health", property="sections", fields=[
                _yn("hf_available", "Health facility available?"),
                _f("hf_functional", "select_one", "Facility functionality", appearance="segmented", options=_ol("facility_functionality"),
                   visible_when={"field": "hf_available", "op": "eq", "value": "yes"}),
                _yn("health_workers_available", "Health workers available?"),
                _yn("access_to_services", "Access to health services?"),
                _f("common_diseases", "select_multi", "Common diseases", appearance="tiles", options=_ol("common_diseases")),
            ]),
        ], pictogram="health"),
        _sec("wash", "Water, sanitation & hygiene", [
            _f("sections_wash", "group", "WASH", property="sections", fields=[
                _yn("safe_water_available", "Safe water available?"),
                _f("water_sources", "select_multi", "Water sources", appearance="tiles", options=_ol("water_sources")),
                _f("water_reliability", "select_one", "Water reliability", appearance="segmented", options=_ol("water_reliability")),
                _f("sanitation_status", "select_one", "Sanitation status", appearance="dropdown", options=_ol("sanitation_status")),
                _yn("waste_disposal_ok", "Waste disposal adequate?"),
            ]),
        ], pictogram="water"),
        _sec("education", "Education", [
            _f("sections_education", "group", "Education", property="sections", fields=[
                _yn("schools_available", "Schools available?"),
                # multi-enum per SRD-W and SRD-M ("Multi: Functional, Partially
                # Functional, Non-Functional, Closed Temporarily, …"). It was
                # published as `select_one` for a long time, which meant a device
                # sent one code where `scoring._school_status` reads a list — see
                # that function and the phase-08 notes.
                _f("school_status", "select_multi", "School status", appearance="tiles", options=_ol("school_status")),
                _yn("teachers_available", "Teachers available?"),
                _yn("learning_resources", "Learning resources available?"),
            ]),
        ], pictogram="school"),
        _sec("livelihood", "Livelihood", [
            _f("sections_livelihood", "group", "Livelihood", property="sections", fields=[
                _yn("food_available", "Food available?"),
                _yn("roads_markets_access", "Access to roads & markets?"),
                _f("economic_activities", "select_multi", "Economic activities", appearance="tiles", options=_ol("economic_activities")),
            ]),
        ], pictogram="market"),
        _sec("protection", "Protection", [
            _f("sections_protection", "group", "Protection", property="sections", fields=[
                _yn("child_protection_concerns", "Child protection concerns?"),
                _yn("gbv_present", "GBV present?"),
                _yn("protection_mechanisms", "Protection mechanisms exist?"),
                _yn("rights_awareness", "Rights awareness?"),
                _yn("safety_security", "Safety & security adequate?"),
            ]),
        ], pictogram="shield"),
        _sec("identified", "Identified needs", [
            _f("identified_needs", "group", "Key needs per sector", fields=[
                _f("health", "longtext", "Health"),
                _f("wash", "longtext", "WASH"),
                _f("education", "longtext", "Education"),
                _f("livelihood", "longtext", "Livelihood"),
                _f("protection", "longtext", "Protection"),
            ]),
        ], pictogram="needs"),
        _sec("priority", "Priority ranking", [
            _f("suggested_ranking", "computed", "Suggested ranking", rule="needs_scoring_v1"),
            _f("final_ranking", "computed", "Final ranking", rule="needs_scoring_v1", help="Reorder to override the suggestion"),
            _f("override_justification", "longtext", "Override justification", visible_when={"field": "final_ranking", "op": "is_answered"}),
            _f("completed_by", "group", "Completed by", fields=[
                _f("name", "text", "Name"),
                _f("designation", "text", "Designation"),
            ]),
        ], pictogram="ranking"),
    ],
    "hidden": ["weightset_version", "normalized"],
}

# --------------------------------------------------------------------------- #
# MOB-10 — Needs Prioritization (wizard: source assessment, then one need per
# step; ranked list computed on-device by the shared rule — M-MOB10, FR-M-011)
# --------------------------------------------------------------------------- #
MOB10_RENDER = {
    "contract": "rendering-v1",
    "tool": "MOB-10",
    "title": _L("Needs Prioritization"),
    "mode": "wizard",
    "sections": [
        _sec("source", "Source assessment", [
            _f("community", "reference", "Community", options=_ref("community")),
            _f("assessment", "reference", "Needs assessment", options={"source": "reference", "entity": "submission", "tool": "mob09_needs"}),
        ], pictogram="link"),
        _sec("needs", "Prioritize needs", [
            _f("items", "repeatable_group", "Needs", appearance="step_per_item", item_label_field="need", fields=[
                _f("need", "longtext", "Need"),
                _f("sector", "select_one", "Sector", appearance="dropdown", options=_ol("priority_sectors")),
                _f("negative_impact", "select_one", "Negative impact", appearance="segmented", options=_ol("impact_level")),
                _f("actionable", "select_one", "Actionable by community?", appearance="segmented", options=_ol("actionable")),
                _f("resources", "select_one", "Resources", appearance="segmented", options=_ol("resource_availability")),
            ]),
        ], pictogram="ranking"),
    ],
    "hidden": [],
}

# --------------------------------------------------------------------------- #
# MOB-11 — Problem Tree (form; causes/effects are 2-level trees)
# --------------------------------------------------------------------------- #


def _tree_field(fid: str, en: str, child_en: str) -> dict:
    return _f(fid, "repeatable_group", en, appearance="card_list", item_label_field="text", fields=[
        _f("text", "longtext", en),
        _f("children", "repeatable_group", child_en, appearance="card_list", item_label_field="text", fields=[
            _f("text", "longtext", child_en),
        ]),
    ])


MOB11_RENDER = {
    "contract": "rendering-v1",
    "tool": "MOB-11",
    "title": _L("Problem Tree"),
    "mode": "form",
    "sections": [
        _sec("tree", "Problem tree", [
            _f("community", "reference", "Community", options=_ref("community")),
            _f("core_problem", "longtext", "Core problem"),
            _tree_field("root_causes", "Root cause", "Deeper cause"),
            _tree_field("effects", "Effect", "Further effect"),
        ], pictogram="tree"),
    ],
    "hidden": [],
}

# --------------------------------------------------------------------------- #
# MOB-12 — Problem Analysis (form + repeatable card list)
# --------------------------------------------------------------------------- #
MOB12_RENDER = {
    "contract": "rendering-v1",
    "tool": "MOB-12",
    "title": _L("Problem Analysis"),
    "mode": "form",
    "sections": [
        _sec("problems", "Problem analysis", [
            _f("community", "reference", "Community", options=_ref("community")),
            _f("completed_by", "text", "Completed by"),
            _f("problems", "repeatable_group", "Problems", appearance="card_list", item_label_field="reported_problem", fields=[
                _f("stakeholder_name", "text", "Stakeholder"),
                _f("reported_problem", "longtext", "Reported problem"),
                _f("root_causes", "longtext", "Root causes"),
                _f("consequences", "longtext", "Consequences"),
                _f("category", "select_one", "Category", appearance="segmented", options=_ol("problem_category")),
                _f("priority_level", "select_one", "Priority", appearance="segmented", options=_ol("priority_level")),
                _f("proposed_action", "longtext", "Proposed action"),
                _f("responsible_persons", "text", "Responsible persons"),
                # A date picker, not free text: M-MOB12-010 / W-MOB12 say so, and a
                # row whose timeline reads "next quarter" cannot be sorted, filtered
                # or chased. Stored as an ISO date string, which the JSONB row already
                # holds as a string — no model change, no migration.
                _f("timeline", "date", "Timeline"),
            ]),
        ], pictogram="problem"),
    ],
    "hidden": [],
}

# --------------------------------------------------------------------------- #
# MON-01 row delta — a system record (living-tracker row update riding the sync
# batch); never rendered as a form. All properties hidden by contract.
# --------------------------------------------------------------------------- #
MON01_RENDER = {
    "contract": "rendering-v1",
    "tool": "MON-01",
    "title": _L("Tracker Row Update"),
    "mode": "system",
    "sections": [],
    "hidden": ["tracker", "row_id", "row_version", "changes"],
}

MON03_RENDER = {
    "contract": "rendering-v1",
    "tool": "MON-03",
    "title": _L("Transition Tracker Row Update"),
    "mode": "system",
    "sections": [],
    "hidden": ["tracker", "row_id", "row_version", "changes"],
}

# --------------------------------------------------------------------------- #
# MON-02 — Supervision Checklist (sectioned: header, 13 preset focus areas,
# closing; the preset rows come from the supervision_focus_areas option list)
# --------------------------------------------------------------------------- #
MON02_RENDER = {
    "contract": "rendering-v1",
    "tool": "MON-02",
    "title": _L("Supervision Visit"),
    "mode": "sectioned",
    "sections": [
        _sec("visit", "Visit details", [
            _f("community", "reference", "Community", options=_ref("community")),
            _f("organization_name", "text", "Organization"),
            _f("visit_date", "date", "Date of visit"),
            _f("supervisors", "text", "Supervisors"),
        ], pictogram="clipboard"),
        _sec("areas", "Focus areas", [
            _f("focus_areas", "repeatable_group", "Focus areas", appearance="preset_items", options=_ol("supervision_focus_areas"), item_label_field="area", fields=[
                _f("area", "select_one", "Focus area", appearance="dropdown", options=_ol("supervision_focus_areas")),
                _f("status", "select_one", "Status", appearance="segmented", options=_ol("supervision_status")),
                _f("observations", "longtext", "Observations / comments"),
                _f("follow_up_action", "longtext", "Follow-up action needed"),
            ]),
        ], pictogram="checklist"),
        _sec("closing", "Closing", [
            _f("general_comments", "longtext", "General comments"),
            _f("prepared_by", "group", "Prepared by", fields=[
                _f("name", "text", "Name"),
                _f("designation", "text", "Designation"),
            ]),
        ], pictogram="signature"),
    ],
    "hidden": [],
}

# --------------------------------------------------------------------------- #
# The activity anchor (W-MON-04-040) — one header, three tools
# --------------------------------------------------------------------------- #
# The plan-row id is answered by tapping a row in the community's cached plan (a
# handset augmentation writes it and the header fields it implies); it is only
# meaningful for the two planned sources, so skip logic clears it for `unplanned`.
_SOURCE_PLANNED = {"field": "activity_source_kind", "op": "in", "value": ["action_plan", "transition_roadmap"]}


def _activity_session_fields() -> list:
    """The "which activity is this about?" header, shared by MON-04 v2 and REP-03.

    A function rather than a constant so each render owns its own field dicts, and
    shared so an attendance sheet and the payment sheet built against it can never
    disagree about how an activity is identified — which is the whole basis of REP-03's
    validation. REP-05 asks the same question through `TemplateSpec.scope_any_of`; the
    vocabulary (`report_activity_source`) is the same list in all three places.
    """
    return [
        _f("community", "reference", "Community", options=_ref("community")),
        _f("activity_source_kind", "select_one", "Where does this activity come from?", appearance="segmented", options=_ol("report_activity_source")),
        _f("activity_source_id", "text", "Plan row", visible_when=_SOURCE_PLANNED, help="Picked from the community's plan"),
        _f("activity_title", "text", "Activity title"),
        _f("activity_location", "text", "Activity location"),
        _f("activity_start", "date", "Start date"),
        _f("activity_end", "date", "End date"),
    ]


# --------------------------------------------------------------------------- #
# MON-04 — Attendance (sectioned: session header + attendee card list)
# --------------------------------------------------------------------------- #
MON04_RENDER = {
    "contract": "rendering-v1",
    "tool": "MON-04",
    "title": _L("Attendance"),
    "mode": "sectioned",
    "sections": [
        _sec("session", "Session", [
            _f("community", "reference", "Community", options=_ref("community")),
            _f("activity_title", "text", "Activity title"),
            _f("activity_location", "text", "Activity location"),
            _f("activity_start", "date", "Start date"),
            _f("activity_end", "date", "End date"),
        ], pictogram="calendar"),
        _sec("attendees", "Attendees", [
            _f("attendees", "repeatable_group", "Attendees", appearance="card_list", item_label_field="full_name", fields=[
                _f("full_name", "text", "Full name", help="First, middle and last name"),
                _f("sex", "select_one", "Sex", appearance="segmented", options=_ol("sex")),
                _f("special_need", "yes_no", "Person with special need?"),
                _f("location_community", "text", "Location / community"),
                _f("organization", "text", "Organization"),
                _f("designation", "text", "Designation"),
                _f("phone", "phone", "Phone number", keyboard="phone"),
                _f("email", "email", "Email", keyboard="email"),
                _f("signature_present", "yes_no", "Signature present?"),
            ]),
        ], pictogram="group"),
    ],
    "hidden": [],
}

# --------------------------------------------------------------------------- #
# REP-07 — House-to-House Tally Sheet (OPV). Sectioned: the day + identifiers,
# the auto-numbered household counter sequence (M-REP-001), then the end-of-day
# blocks. `revisit_summary` is device-computed from the linked REP-06 records
# (shared rule rep07_revisit_summary_v1) and re-derived server-side on approval.
# --------------------------------------------------------------------------- #
REP07_RENDER = {
    "contract": "rendering-v1",
    "tool": "REP-07",
    "title": _L("House-to-House Tally"),
    "mode": "sectioned",
    "sections": [
        _sec("day", "Campaign day", [
            _f("dip_day", "reference", "DIP day", options=_ref("dip_day"), help="Your team's approved plan for this day"),
            _f("implementation_date", "date", "Date of implementation"),
            _f("identifiers", "group", "Identifiers", fields=[
                _f("state", "text", "State"),
                _f("lga", "text", "LGA"),
                _f("ward", "text", "Ward"),
                _f("settlement", "text", "Settlement"),
                _f("team_code", "text", "Team"),
                _f("vaccinator_names", "text", "Vaccinator(s)"),
                _f("recorder_name", "text", "Recorder"),
                _f("first_household_landmark", "text", "First household landmark"),
                _f("last_household_landmark", "text", "Last household landmark"),
            ]),
        ], pictogram="calendar"),
        _sec("households", "Households", [
            _f("households", "repeatable_group", "Households", appearance="counter_sequence", item_label_field="n", fields=[
                _f("n", "integer", "Household number", keyboard="numeric", constraints={"min": 1}),
                _f("children_u5", "integer", "Children under 5", appearance="stepper", keyboard="numeric", constraints={"min": 0}),
                _f("children_immunized", "integer", "Children immunized", appearance="stepper", keyboard="numeric", constraints={"min": 0}, help="Cannot exceed children under 5"),
            ]),
        ], pictogram="household"),
        _sec("out_of_house", "Out-of-house immunizations", [
            _f("out_of_house", "group", "Children immunized outside the home", fields=[
                _f("streets", "integer", "Streets", keyboard="numeric", constraints={"min": 0}),
                _f("parks", "integer", "Parks", keyboard="numeric", constraints={"min": 0}),
                _f("schools", "integer", "Schools", keyboard="numeric", constraints={"min": 0}),
                _f("water_points", "integer", "Water points", keyboard="numeric", constraints={"min": 0}),
                _f("social_events", "integer", "Social events", keyboard="numeric", constraints={"min": 0}),
            ]),
        ], pictogram="street"),
        _sec("zero_dose", "Zero-dose children", [
            _f("zero_dose", "group", "Zero-dose children immunized", fields=[
                _f("months_0_11", "integer", "0–11 months", keyboard="numeric", constraints={"min": 0}),
                _f("months_12_59", "integer", "12–59 months", keyboard="numeric", constraints={"min": 0}),
            ]),
        ], pictogram="baby"),
        _sec("surveillance", "Surveillance", [
            _f("surveillance", "group", "Surveillance signals", fields=[
                _f("afp_cases_seen", "integer", "AFP cases seen", keyboard="numeric", constraints={"min": 0}),
                _f("guinea_worm_seen", "yes_no", "Guinea worm seen in the last 12 months?"),
            ]),
        ], pictogram="alert"),
        _sec("vaccines", "Vaccine accountability", [
            _f("vaccine_accountability", "repeatable_group", "Vials per vaccine", appearance="preset_items", options=_ol("vaccine_types"), item_label_field="vaccine", fields=[
                _f("vaccine", "select_one", "Vaccine", appearance="segmented", options=_ol("vaccine_types")),
                _f("vials_received", "integer", "Vials received", keyboard="numeric", constraints={"min": 0}),
                _f("vials_used", "integer", "Vials used", keyboard="numeric", constraints={"min": 0}),
                _f("vials_returned", "integer", "Vials returned unused", keyboard="numeric", constraints={"min": 0}, help="Used plus returned cannot exceed received"),
            ]),
        ], pictogram="vial"),
        _sec("supervision", "Supervisor visits", [
            _f("supervisor_visits", "repeatable_group", "Visits", appearance="card_list", item_label_field="supervisor_name", fields=[
                _f("supervisor_name", "text", "Supervisor"),
                _f("household_at_meet", "integer", "Household number when met", keyboard="numeric", constraints={"min": 0}),
                _f("household_at_leave", "integer", "Household number when left", keyboard="numeric", constraints={"min": 0}),
                _f("time", "text", "Time"),
            ]),
        ], pictogram="supervisor"),
        _sec("revisits", "Revisit summary", [
            _f("revisit_summary", "computed", "Revisit summary", rule="rep07_revisit_summary_v1", help="Auto-filled from the day's non-compliance records"),
        ], pictogram="repeat"),
    ],
    "hidden": [],
}

# --------------------------------------------------------------------------- #
# REP-06 — Non-Compliance / Child-Absent Redo. One card per household; revisit
# fields unlock on `revisited = yes` (M-REP-003) — the skip logic below is the
# declarative half of the same rule the cross-checks enforce (M-REP-002).
# --------------------------------------------------------------------------- #
_REVISITED_YES = {"field": "revisited", "op": "eq", "value": "yes"}

REP06_RENDER = {
    "contract": "rendering-v1",
    "tool": "REP-06",
    "title": _L("Non-Compliance / Redo"),
    "mode": "sectioned",
    "sections": [
        _sec("day", "Campaign day", [
            _f("dip_day", "reference", "DIP day", options=_ref("dip_day")),
            _f("implementation_date", "date", "Date of implementation"),
        ], pictogram="calendar"),
        _sec("rows", "Households", [
            _f("rows", "repeatable_group", "Households", appearance="card_list", item_label_field="household_number", fields=[
                _f("settlement", "text", "Settlement"),
                _f("household_number", "text", "Household number"),
                _f("head_name", "text", "Household head"),
                _f("location_street", "text", "Location / street"),
                _f("children_absent_count", "integer", "Children absent", keyboard="numeric", constraints={"min": 0}),
                _f("children_noncompliant_count", "integer", "Non-compliant children", keyboard="numeric", constraints={"min": 0}),
                _f("reason_code", "select_one", "Reason", appearance="dropdown", options=_ol("noncompliance_reason_codes")),
                _f("reason_other", "text", "Other reason", visible_when={"field": "reason_code", "op": "is_answered"}),
                _f("revisited", "yes_no", "Revisited?"),
                _f("revisit_date", "date", "Revisit date", visible_when=_REVISITED_YES),
                _f("children_immunized_on_revisit", "integer", "Children immunized on revisit", keyboard="numeric", constraints={"min": 0}, visible_when=_REVISITED_YES),
                _f("children_not_immunized", "integer", "Children still not immunized", keyboard="numeric", constraints={"min": 0}, visible_when=_REVISITED_YES),
                _f("who_intervened", "text", "Who intervened", visible_when=_REVISITED_YES),
            ]),
        ], pictogram="household"),
    ],
    "hidden": [],
}

# --------------------------------------------------------------------------- #
# REP-07 v2 (phase 47, M-REP-010) — the campaign day as a workspace. Each section is
# a tile the worker returns to through the day: the household counter sequence now
# carries the zero-dose and missed-children steppers, and the NC-1 reason and head of
# household unfold on the card only once a child was missed (skip logic, §6). A second
# counter sequence tallies out-of-house sites; the same-day revisits ride here too.
# `counter_sequence` is children-driven: `n` is auto-numbered, every stepper child is
# a large −/+ target, any other child renders below them with its own widget.
# `max_field` caps immunized at the household's own under-5 count (§7).
# --------------------------------------------------------------------------- #
_ABSENT = {"field": "children_absent", "op": "gte", "value": 1}
_NONCOMPLIANT = {"field": "children_noncompliant", "op": "gte", "value": 1}
_MISSED = {"any": [_ABSENT, _NONCOMPLIANT]}
_REASON_GIVEN = {"any": [{"field": "absent_reason_code", "op": "is_answered"}, {"field": "noncompliance_reason_code", "op": "is_answered"}]}


def _revisit_row_fields(*, with_origin: bool) -> list:
    """The NC-1 revisit columns — one list for both the tally's same-day `revisits`
    and REP-06 v2's rows, so the two cannot drift apart."""
    origin = [_f("origin_tally_household_n", "integer", "Household on the tally", keyboard="numeric", constraints={"min": 1}, help="Filled when this row came from your tally")] if with_origin else []
    return [
        *([_f("settlement", "text", "Settlement")] if with_origin else []),
        _f("household_number", "text", "Household number"),
        *origin,
        *([
            _f("head_name", "text", "Household head"),
            _f("location_street", "text", "Location / street"),
            _f("children_absent_count", "integer", "Children absent", keyboard="numeric", constraints={"min": 0}),
            _f("children_noncompliant_count", "integer", "Non-compliant children", keyboard="numeric", constraints={"min": 0}),
            _f(
                "absent_reason_code", "select_one", "Reason absent", appearance="dropdown", options=_ol("child_absent_reason_codes"),
                visible_when={"field": "children_absent_count", "op": "gte", "value": 1},
            ),
            _f(
                "noncompliance_reason_code", "select_one", "Reason for non-compliance", appearance="dropdown", options=_ol("noncompliance_reason_codes"),
                visible_when={"field": "children_noncompliant_count", "op": "gte", "value": 1},
            ),
            _f("reason_other", "text", "Other reason", visible_when=_REASON_GIVEN),
        ] if with_origin else []),
        _f("revisited", "yes_no", "Revisited?"),
        _f("revisit_date", "date", "Revisit date", visible_when=_REVISITED_YES),
        _f("children_immunized_on_revisit", "integer", "Children immunized on revisit", keyboard="numeric", constraints={"min": 0}, visible_when=_REVISITED_YES),
        _f("children_not_immunized", "integer", "Children still not immunized", keyboard="numeric", constraints={"min": 0}, visible_when=_REVISITED_YES),
        _f("who_intervened_code", "select_one", "Who intervened to resolve", appearance="dropdown", options=_ol("revisit_intervener_codes"), visible_when=_REVISITED_YES),
        _f("who_intervened", "text", "Who intervened (name)", visible_when=_REVISITED_YES),
    ]


REP07_RENDER_V2 = {
    "contract": "rendering-v1",
    "tool": "REP-07",
    "title": _L("Campaign Day — House-to-House Tally"),
    "mode": "sectioned",
    "sections": [
        _sec("day", "Campaign day", [
            _f("dip_day", "reference", "DIP day", options=_ref("dip_day"), help="Your team's approved plan for this day"),
            _f("implementation_date", "date", "Date of implementation"),
            _f("identifiers", "group", "Identifiers", fields=[
                _f("state", "text", "State"),
                _f("lga", "text", "LGA"),
                _f("ward", "text", "Ward"),
                _f("settlement", "text", "Settlement"),
                _f("team_code", "text", "Team"),
                _f("vaccinator_names", "text", "Vaccinator(s)"),
                _f("recorder_name", "text", "Recorder"),
                _f("first_household_landmark", "text", "First household: owner, address and landmark"),
                _f("last_household_landmark", "text", "Last household: owner, address and landmark", help="Fill at the end of the day"),
            ]),
        ], pictogram="calendar"),
        _sec("households", "House to house", [
            _f("households", "repeatable_group", "Households", appearance="counter_sequence", item_label_field="n", fields=[
                _f("n", "integer", "Household number", keyboard="numeric", constraints={"min": 1}),
                _f("children_u5", "integer", "Children under 5", appearance="stepper", keyboard="numeric", constraints={"min": 0}),
                _f(
                    "children_immunized", "integer", "Children immunized", appearance="stepper", keyboard="numeric",
                    constraints={"min": 0, "max_field": "children_u5"}, help="Cannot exceed children under 5",
                ),
                _f("zero_dose_0_11", "integer", "ZDI 0–11 months", appearance="stepper", keyboard="numeric", constraints={"min": 0}, help="Zero-dose children immunized"),
                _f("zero_dose_12_59", "integer", "ZDI 12–59 months", appearance="stepper", keyboard="numeric", constraints={"min": 0}, help="Zero-dose children immunized"),
                _f("children_absent", "integer", "Children absent", appearance="stepper", keyboard="numeric", constraints={"min": 0}, help="Marks the household R — revisit"),
                _f("children_noncompliant", "integer", "Non-compliant children", appearance="stepper", keyboard="numeric", constraints={"min": 0}, help="Marks the household N — non-compliance"),
                _f("head_name", "text", "Household head", visible_when=_MISSED),
                _f("location_street", "text", "Location / street", visible_when=_MISSED),
                _f("absent_reason_code", "select_one", "Reason absent", appearance="dropdown", options=_ol("child_absent_reason_codes"), visible_when=_ABSENT),
                _f("noncompliance_reason_code", "select_one", "Reason for non-compliance", appearance="dropdown", options=_ol("noncompliance_reason_codes"), visible_when=_NONCOMPLIANT),
                _f("reason_other", "text", "Other reason", visible_when=_REASON_GIVEN),
            ]),
        ], pictogram="household"),
        _sec("out_of_house", "Out of house (marks)", [
            _f(
                "out_of_house_sites", "repeatable_group", "Sites", appearance="counter_sequence", item_label_field="n",
                help="Streets, motor parks, playgrounds, schools, water points, social events",
                fields=[
                    _f("n", "integer", "Site number", keyboard="numeric", constraints={"min": 1}),
                    _f("site_type", "select_one", "Type of site", appearance="segmented", options=_ol("out_of_house_site_types")),
                    _f("children_immunized", "integer", "Children immunized here", appearance="stepper", keyboard="numeric", constraints={"min": 0}),
                ],
            ),
        ], pictogram="street"),
        _sec("revisits", "Revisits", [
            _f(
                "revisits",
                "repeatable_group",
                "Households revisited today",
                appearance="card_list",
                item_label_field="household_number",
                help="Households you flagged absent or non-compliant appear here",
                fields=_revisit_row_fields(with_origin=False),
            ),
        ], pictogram="repeat"),
        _sec("end_of_day", "End of day", [
            _f("surveillance", "group", "Surveillance signals", fields=[
                _f("afp_cases_seen", "integer", "AFP cases seen in this settlement", keyboard="numeric", constraints={"min": 0}),
                _f("guinea_worm_seen", "yes_no", "Guinea worm seen in the last 12 months?"),
            ]),
            _f("vaccine_accountability", "repeatable_group", "Vials per vaccine", appearance="preset_items", options=_ol("vaccine_types"), item_label_field="vaccine", fields=[
                _f("vaccine", "select_one", "Vaccine", appearance="segmented", options=_ol("vaccine_types")),
                _f("vials_received", "integer", "Vials received", keyboard="numeric", constraints={"min": 0}),
                _f("vials_used", "integer", "Vials used", keyboard="numeric", constraints={"min": 0}),
                _f("vials_returned", "integer", "Vials returned unused", keyboard="numeric", constraints={"min": 0}, help="Used plus returned cannot exceed received"),
            ]),
            _f("supervisor_visits", "repeatable_group", "Supervisor visits", appearance="card_list", item_label_field="supervisor_name", fields=[
                _f("supervisor_name", "text", "Supervisor"),
                _f("household_at_meet", "integer", "Household number when met", keyboard="numeric", constraints={"min": 0}),
                _f("household_at_leave", "integer", "Household number when left", keyboard="numeric", constraints={"min": 0}),
                _f("time", "text", "Time"),
            ]),
        ], pictogram="vial"),
        _sec("summary", "Day summary", [
            _f("day_summary", "computed", "Today's tally", rule="rep07_day_summary_v1", help="Totals of everything above — check before you submit"),
        ], pictogram="checklist"),
    ],
    "hidden": [],
}

REP06_RENDER_V2 = {
    "contract": "rendering-v1",
    "tool": "REP-06",
    "title": _L("Revisits — Child Absent / Non-Compliance"),
    "mode": "sectioned",
    "sections": [
        _sec("day", "Campaign day", [
            _f("dip_day", "reference", "DIP day", options=_ref("dip_day")),
            _f("implementation_date", "date", "Date of implementation"),
        ], pictogram="calendar"),
        _sec("rows", "Households to revisit", [
            _f(
                "rows",
                "repeatable_group",
                "Households",
                appearance="card_list",
                item_label_field="household_number",
                help="Households you flagged on the tally appear here to revisit",
                fields=_revisit_row_fields(with_origin=True),
            ),
        ], pictogram="household"),
    ],
    "hidden": [],
}

# MOB-13 day plan (W-MOB13-050, M-MOB13-020). The field leg of the micro-plan: the
# team files ONE day against a DIP header the supervisor opened on the web. The
# sections follow the paper sheet's columns left to right, and every field id is
# the `DIPDayPlan` column it lands in, so the materializer is a copy, not a mapping.
_SCATTERED_YES = {"field": "scattered_households", "op": "eq", "value": "yes"}

MOB13_DAY_RENDER = {
    "contract": "rendering-v1",
    "tool": "MOB-13",
    "title": _L("Day Plan"),
    "mode": "sectioned",
    "sections": [
        _sec("plan", "Which plan, which day", [
            _f("dip", "reference", "Implementation plan", options=_ref("dip"), help="The round your supervisor opened for your team"),
            _f("day_date", "date", "Date of implementation"),
        ], pictogram="calendar"),
        _sec("settlement", "Settlement", [
            _f("settlement_name", "text", "Settlement / area name"),
            _f("distance_from_meeting_point", "text", "Distance from the take-off point", help="e.g. 3 km"),
            _f("estimated_travel_time", "text", "Time required to reach it", help="e.g. 45 minutes"),
            _f("transport", "select_one", "Means of transport", appearance="dropdown", options=_ol("transport_type")),
            _f("settlement_profile", "longtext", "Settlement profile"),
            _f("scattered_households", "yes_no", "Scattered households?"),
            _f("scattered_household_heads", "repeatable_group", "Household heads", appearance="card_list", item_label_field="head_name", visible_when=_SCATTERED_YES, fields=[
                _f("head_name", "text", "Household head"),
            ]),
            _f("high_risk", "yes_no", "High-risk settlement?"),
        ], pictogram="village"),
        _sec("route", "Route and meeting point", [
            _f("start_point", "text", "Start point landmark"),
            _f("via_midpoint", "text", "Via / midpoint"),
            _f("end_point", "text", "End point landmark"),
            _f("team_meeting_point", "text", "Team meeting point"),
            _f("social_event", "text", "Social event on the day"),
        ], pictogram="road"),
        _sec("places", "Important places", [
            _f("important_places", "repeatable_group", "Places to visit", appearance="card_list", item_label_field="type", fields=[
                _f("type", "select_one", "Place", appearance="dropdown", options=_ol("important_places")),
                _f("details", "text", "Details"),
            ]),
        ], pictogram="map_pin"),
        _sec("targets", "Targets for the day", [
            _f("households_planned", "integer", "Households planned", keyboard="numeric", constraints={"min": 0}),
            _f("vaccine_doses_required", "integer", "Vaccine doses required", keyboard="numeric", constraints={"min": 0}),
            _f("vials_given", "integer", "Vials given", keyboard="numeric", constraints={"min": 0}),
            _f("safety_boxes", "integer", "Safety boxes", keyboard="numeric", constraints={"min": 0}),
        ], pictogram="clipboard"),
    ],
    "hidden": [],
}

# MOB-13 day outcome (W-MOB13-060): system mode, like the tracker row update — the
# schedule card is the UI, this document is the wire shape.
MOB13_OUTCOME_RENDER = {
    "contract": "rendering-v1",
    "tool": "MOB-13",
    "title": _L("Day Plan Outcome"),
    "mode": "system",
    "sections": [],
    "hidden": ["dip_day", "outcome_version", "status", "reason_code", "comment"],
}

# --------------------------------------------------------------------------- #
# Later published renders.
#
# A presentation change that follows a *schema* change has to be versioned with
# it, because the two halves are checked against each other: a field's bound
# option list must name the same codes as the `enum` beside it
# (test_bound_option_lists_name_the_same_codes_as_the_schema_pins). Attaching one
# render block to every version — which build_documents did until mob04 v2 — can
# only work while revisions are schema-only, as MOB-02 v2's phone pattern was.
# --------------------------------------------------------------------------- #


def _with_section(render: dict, section_id: str, fields: list) -> dict:
    """`render` with one section's fields replaced.

    Derived rather than retyped so a later edit to a *shared* section cannot
    silently apply to one version and not the other — only the section named
    here is allowed to differ between them.
    """
    if not any(s["id"] == section_id for s in render["sections"]):
        raise KeyError(f"no section '{section_id}' to revise")
    return {
        **render,
        "sections": [
            {**s, "fields": fields} if s["id"] == section_id else s
            for s in render["sections"]
        ],
    }


# v2 — road access is a yes/no answer, offered as a dropdown.
#
# v1's five codes (all_season, dry_season_only, footpath_only, waterway,
# no_access) described *how* a community is reached; the programme asked for the
# simpler question of *whether* it is reachable by road at all, so the field is
# rebound to the shared `yes_no` list and the enum narrows to match. The five
# codes are not a superset of yes/no, so this cannot reconcile v1 in place: a
# stored `dry_season_only` still has to validate against the version it was
# captured under (P-QA-5), which is exactly what a new row preserves.
#
# `road_accessibility` the option list stays seeded and active on purpose — v1
# is still published, still binds it, and is still what labels every answer
# already captured. Nothing reads a retired list back into prose.
MOB04_RENDER_V2 = _with_section(MOB04_RENDER, "transport", [
    _f("road_accessibility", "select_one", "Road accessibility", appearance="dropdown", options=_ol("yes_no")),
    # Unchanged from v1, and restated here rather than spliced in so the section
    # reads as one screen: a worker is answering "can you drive there, and what
    # do people actually use" in one place.
    _f("transport_means", "select_multi", "Means of transport", appearance="tiles", options=_ol("transport_type")),
])

# v3 — the qualification section also asks for the discipline studied. A dropdown,
# not tiles: the list is long (thirty-odd fields of study) and grows as admins add to
# it in Reference Data, and only one answer is taken.
MOB02_RENDER_V3 = _with_section(MOB02_RENDER, "qualification", [
    _f("qualifications", "select_multi", "Highest qualifications", appearance="tiles", options=_ol("qualifications")),
    _f("discipline", "select_one", "Discipline", appearance="dropdown", options=_ol("disciplines"), help="The field of study, e.g. Engineering, Pharmacy"),
])

# v2 — the session header names the activity the sheet was signed for.
#
# v1 asked for a title and nothing else, so an attendance sheet was evidence for an
# activity only by inference: same community, overlapping dates, similar words. That
# inference is what REP-05's facts had to make and what a payment sheet could not
# safely make at all. v2 adds the anchor the worker already knows at the venue.
#
# Only the `session` section forks; the attendee card list is byte-for-byte v1's, and
# `_with_section` is what guarantees that rather than a promise in this comment.
MON04_RENDER_V2 = _with_section(MON04_RENDER, "session", _activity_session_fields())

# code → {version: render block} for every version whose *presentation* differs
# from v1's. A code absent here uses RENDERS[code] for all its versions.
RENDER_REVISIONS: dict[str, dict[int, dict]] = {
    "mob02_screening": {3: MOB02_RENDER_V3},
    "mob04_community": {2: MOB04_RENDER_V2},
    "mon04_attendance": {2: MON04_RENDER_V2},
    "rep07_tally": {2: REP07_RENDER_V2},
    "rep06_noncompliance": {2: REP06_RENDER_V2},
}

MOB08_ACTIVITY_RENDER = {
    "contract": "rendering-v1",
    "tool": "MOB-08",
    "title": _L("Action Plan"),
    "mode": "form",
    "sections": [
        _sec(
            "activity",
            "Activity",
            [
                _f("community", "reference", "Community", options=_ref("community")),
                _f("activity", "text", "Activity"),
                _f("objective", "longtext", "Objective"),
                _f("responsible_person_team", "text", "Responsible person / team"),
                _f("resources_needed", "longtext", "Resources needed"),
                _f("partners_stakeholders", "text", "Partners / stakeholders"),
                _f("timeline", "text", "Timeline", help="Free text — e.g. Q2, or June to August"),
                _f("expected_outcome", "longtext", "Expected outcome"),
                _f("key_indicators", "longtext", "Key indicators"),
                # Codes come from the shared `plan_activity_status` list, so the
                # handset and the web plan grid cannot disagree about them.
                _f("status", "select_one", "Status", appearance="segmented", options=_ol("plan_activity_status")),
                _f("mov", "text", "Means of verification"),
            ],
            pictogram="plan",
        ),
    ],
    "hidden": [],
}


MOB18_ACTIVITY_RENDER = {
    "contract": "rendering-v1",
    "tool": "MOB-18",
    "title": _L("Transition Roadmap"),
    "mode": "form",
    "sections": [
        _sec(
            "activity",
            "Activity",
            [
                _f("community", "reference", "Community", options=_ref("community")),
                _f("activity", "text", "Activity"),
                _f("description_of_action", "longtext", "Description of action"),
                _f("transition_milestone", "text", "Transition milestone"),
                _f("responsible_persons_team", "text", "Responsible persons / team"),
                # The contract's first use of `date_range`, reserved since v1. One
                # control rather than two fields, because a range with an end before
                # its start is not two bad answers — it is one, and only a control
                # holding both halves can say so.
                _f("timeline", "date_range", "Timeline", appearance="month", help="From and to, by month"),
            ],
            pictogram="plan",
        ),
    ],
    "hidden": [],
}


# --------------------------------------------------------------------------- #
# REP-01 / REP-02 / REP-05 — the field-filed narrative reports (W-REP-008,
# M-REP-005..007). Long prose everywhere, because that is what the workbook asks
# for; the grids are the worker's own rows. See seed_form_schemas for why photos
# and `prepared_by` are absent.
# --------------------------------------------------------------------------- #
REP01_WEEKLY_RENDER = {
    "contract": "rendering-v1",
    "tool": "REP-01",
    "title": _L("Weekly Field Report"),
    "mode": "form",
    "sections": [
        _sec("report", "Weekly report", [
            _f("community", "reference", "Community", options=_ref("community"), help="Leave blank for a project-wide week"),
            # One ISO week, one tap: the control writes Monday and Sunday as full
            # dates, so the server sees an ordinary range (rendering.py, `week`).
            _f("period", "date_range", "Period (week)", appearance="week", help="Monday to Sunday"),
            _f("locations_covered", "text", "Locations covered", help="Communities, wards or LGAs worked in this week"),
            _f("summary_of_activities", "longtext", "Summary of activities"),
            _f("planned_target", "longtext", "Planned target"),
            _f("target_achieved", "longtext", "Target achieved"),
            _f("community_feedback", "longtext", "Community feedback"),
            _f("successes", "longtext", "Successes"),
            _f("mov", "longtext", "Means of verification (MOV)", help="Name the evidence; photos are attached on the web"),
            _f("challenges", "longtext", "Challenges"),
            _f("recommendations_next_week", "longtext", "Recommendations for next week"),
        ], pictogram="calendar"),
    ],
    "hidden": [],
}

REP02_MONTHLY_RENDER = {
    "contract": "rendering-v1",
    "tool": "REP-02",
    "title": _L("Monthly Narrative Report"),
    "mode": "sectioned",
    "sections": [
        _sec("basic_info", "Basic information", [
            _f("community", "reference", "Community", options=_ref("community"), help="Leave blank for a project-wide month"),
            _f("basic_info", "group", "Basic information", fields=[
                # A single month (`YYYY-MM`) — `date` with the `month` appearance,
                # not a range: a reporting month is one value.
                _f("reporting_month", "date", "Reporting month", appearance="month"),
                _f("location", "text", "Location", help="Community, LGA or region"),
                _f("prepared_by_name", "text", "Prepared by — name"),
                _f("prepared_by_role", "text", "Prepared by — role"),
            ]),
        ], pictogram="clipboard"),
        _sec("introduction", "Introduction", [
            _f("introduction", "longtext", "Introduction", help="The month's highlights, major accomplishments and general progress"),
        ], pictogram="speech"),
        _sec("activities", "Program activities", [
            _f("activities", "repeatable_group", "Activities", appearance="card_list", item_label_field="activity", fields=[
                _f("activity", "text", "Activity"),
                _f("date", "date", "Date"),
                _f("location", "text", "Location"),
                _f("participants", "integer", "Participants", keyboard="numeric", constraints={"min": 0}),
                _f("description", "longtext", "Description"),
            ]),
        ], pictogram="checklist"),
        _sec("performance", "Program performance", [
            _f("program_performance", "repeatable_group", "Targets vs achievement", appearance="card_list", item_label_field="indicator", fields=[
                _f("indicator", "text", "Indicator"),
                _f("target", "text", "Target"),
                _f("achieved", "text", "Achieved"),
            ]),
            _f("program_performance_notes", "longtext", "Notes on performance", help="Set target versus achievement"),
        ], pictogram="ranking"),
        _sec("outcomes", "Outcomes", [
            _f("outcomes", "longtext", "Outcomes", help="The results of the activities"),
        ], pictogram="needs"),
        _sec("challenges", "Challenges encountered", [
            _f("challenges", "longtext", "Challenges", help="Difficulties faced during implementation"),
        ], pictogram="problem"),
        _sec("lessons", "Lessons learned", [
            _f("lessons_learned", "longtext", "Lessons learned", help="What worked well and what could be improved"),
        ], pictogram="training"),
        _sec("recommendations", "Recommendations and next steps", [
            _f("recommendations_next_steps", "longtext", "Recommendations and next steps", help="Actions for the upcoming month"),
        ], pictogram="link"),
        _sec("materials", "Photos and supporting materials", [
            _f("photos_materials", "longtext", "Supporting materials", help="List photos, flyers, attendance sheets; attach the files on the web"),
        ], pictogram="clipboard"),
        _sec("sign_off", "Sign-off", [
            _f("sign_off", "group", "Sign-off", fields=[
                _f("name", "text", "Name"),
                _f("role", "text", "Role"),
                _f("date", "date", "Date"),
            ]),
        ], pictogram="signature"),
    ],
    "hidden": [],
}

REP05_ACTIVITY_RENDER = {
    "contract": "rendering-v1",
    "tool": "REP-05",
    "title": _L("Activity Report"),
    "mode": "sectioned",
    "sections": [
        _sec("header", "Activity information", [
            _f("community", "reference", "Community", options=_ref("community")),
            _f("activity_source_kind", "select_one", "Where does this activity come from?", appearance="segmented", options=_ol("report_activity_source")),
            _f("activity_source_id", "text", "Plan row", visible_when=_SOURCE_PLANNED, help="Picked from the community's plan"),
            _f("activity_title", "text", "Activity title"),
            _f("start_date", "date", "Start date"),
            _f("end_date", "date", "End date"),
            _f("amount_budgeted", "integer", "Amount budgeted (₦)", keyboard="numeric", constraints={"min": 0}),
            _f("amount_spent", "integer", "Amount spent (₦)", keyboard="numeric", constraints={"min": 0}),
            _f("activity_status", "select_one", "Activity status", appearance="segmented", options=_ol("plan_activity_status")),
            _f("reporting_period", "date_range", "Reporting period", help="From and to"),
        ], pictogram="clipboard"),
        _sec("overview", "Introduction and overview", [
            _f("intro_overview", "longtext", "Introduction and overview of the activity", help="Briefly describe the activity, required evidence and timeline"),
        ], pictogram="speech"),
        _sec("brief", "Activity brief", [
            _f("activity_brief", "longtext", "Activity brief", help="Objectives, target and strategies deployed for implementation"),
        ], pictogram="checklist"),
        _sec("results", "Results and accomplishments", [
            _f("results_accomplishments", "longtext", "Results and accomplishments", help="The outcomes and results achieved"),
        ], pictogram="ranking"),
        _sec("challenges", "Challenges and mitigation", [
            _f("challenges_mitigation", "longtext", "Challenges and mitigating strategies deployed"),
        ], pictogram="problem"),
        _sec("lessons", "Lessons and recommendations", [
            _f("lessons_recommendations", "longtext", "Lessons and recommendations"),
        ], pictogram="training"),
        _sec("gesi", "Gender equality and social inclusion", [
            _f("gesi", "group", "Number of persons involved", fields=[
                _f("non_disability_male", "integer", "Non-disability — male", keyboard="numeric", constraints={"min": 0}),
                _f("non_disability_female", "integer", "Non-disability — female", keyboard="numeric", constraints={"min": 0}),
                _f("disability_male", "integer", "Disability inclusion — male", keyboard="numeric", constraints={"min": 0}),
                _f("disability_female", "integer", "Disability inclusion — female", keyboard="numeric", constraints={"min": 0}),
                _f("total", "computed", "Total persons involved", rule="rep05_gesi_total_v1", help="Sum of the four counts"),
            ]),
        ], pictogram="group"),
        _sec("unintended", "Unintended outcomes", [
            _f("unintended_outcomes", "longtext", "Unintended outcomes", help="Any unintended outcome discovered during implementation"),
        ], pictogram="needs"),
        _sec("next_steps", "Next steps", [
            _f("next_steps", "repeatable_group", "Next steps", appearance="card_list", item_label_field="activity", fields=[
                _f("activity", "text", "Activity"),
                _f("dri", "text", "DRI", help="Directly responsible individual"),
                _f("timeline", "text", "Timeline"),
            ]),
        ], pictogram="link"),
    ],
    "hidden": [],
}


# --------------------------------------------------------------------------- #
# REP-03 — Payment Sheet (sectioned: the activity + a payee card list)
# --------------------------------------------------------------------------- #
# Deliberately shaped like MON-04: the same activity header, then a card list of
# people. A worker who has just filed the attendance for an activity is filling in
# the same form twice with different columns, and that is the point — the payment
# sheet is validated against the attendance sheet, so the two must identify the
# activity the same way.
#
# Bank details are typed here and never shown back to the field: the web tool masks
# every account number outside `manage_payments` (W-REP-006), and the officer who
# files a sheet cannot read it afterwards.
REP03_PAYMENT_RENDER = {
    "contract": "rendering-v1",
    "tool": "REP-03",
    "title": _L("Payment Sheet"),
    "mode": "sectioned",
    "sections": [
        _sec("session", "Activity", _activity_session_fields(), pictogram="calendar"),
        _sec("payees", "Payees", [
            _f("payees", "repeatable_group", "Payees", appearance="card_list", item_label_field="full_name", fields=[
                _f("full_name", "text", "Full name", help="Exactly as it appears on the attendance sheet"),
                _f("designation", "text", "Designation"),
                _f("phone", "phone", "Phone number", keyboard="phone"),
                _f("account_name", "text", "Account name"),
                _f("account_number", "text", "Account number", keyboard="numeric", help="10-digit NUBAN"),
                _f("bank_name", "text", "Bank"),
                _f("amount", "integer", "Amount (₦)", keyboard="numeric", constraints={"min": 0}),
                _f("signature_present", "yes_no", "Signature present?"),
            ]),
        ], pictogram="group"),
    ],
    "hidden": [],
}


RENDERS: dict[str, dict] = {
    "mob02_screening": MOB02_RENDER,
    "mob04_community": MOB04_RENDER,
    "mob05_stakeholder": MOB05_RENDER,
    "mob07_resource": MOB07_RENDER,
    "mob09_needs": MOB09_RENDER,
    "mob10_prioritization": MOB10_RENDER,
    "mob11_problem_tree": MOB11_RENDER,
    "mob12_problem_analysis": MOB12_RENDER,
    "mob08_activity": MOB08_ACTIVITY_RENDER,
    "mob18_activity": MOB18_ACTIVITY_RENDER,
    "mon01_row_update": MON01_RENDER,
    "mon03_row_update": MON03_RENDER,
    "mon02_supervision": MON02_RENDER,
    "mon04_attendance": MON04_RENDER,
    "rep06_noncompliance": REP06_RENDER,
    "mob13_day_plan": MOB13_DAY_RENDER,
    "mob13_day_outcome": MOB13_OUTCOME_RENDER,
    "rep07_tally": REP07_RENDER,
    "rep01_weekly": REP01_WEEKLY_RENDER,
    "rep02_monthly": REP02_MONTHLY_RENDER,
    "rep03_payment": REP03_PAYMENT_RENDER,
    "rep05_activity": REP05_ACTIVITY_RENDER,
}
