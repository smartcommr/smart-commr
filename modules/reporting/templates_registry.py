"""
Narrative-template declarations (W-REP-001..005).

One `TemplateSpec` per template says three things and nothing else:

  * `sections`  — the prose blocks the editor renders (rich text; empty until a
    human writes them, or until Tier A drafts them in phase 22);
  * `prefill`   — the deterministic elements, each addressed by a **dotted path
    into the facts document**. The path is the element's identity: the value is
    read from the current `ReportFacts` (never copied onto the instance), and a
    manager's edit is recorded against the same path in `prefill_overrides`, so
    the deterministic value is retained by construction (W-REP-005);
  * `gates`     — the sign-off gates that must all be recorded before the
    instance may reach `approved` (W-REP-004: weekly is single-gate, Monthly adds
    its sign-off block, Handover needs both signatories).

`ReportService` reads only this module and `facts.FACTS_BUILDERS`, so phases
20/22 add templates by adding entries here — the lifecycle never changes.
"""

from dataclasses import dataclass, field
from typing import Optional

from .enums import ReportTemplate


@dataclass(frozen=True)
class Section:
    """A prose block. `ai_draftable` is advisory metadata for the FE (and for the
    phase-22 gateway); phase 19 renders every section as empty rich text."""

    key: str
    label: str
    help_text: str = ""
    ai_draftable: bool = True


@dataclass(frozen=True)
class PrefillElement:
    """A deterministic element of the report body.

    `justify=True` marks the classes W-REP-005 names explicitly — targets,
    achieved figures and GESI counts — where an edit is rejected without a
    justification. `kind` tells the FE which control to render.

    A few elements are **manual**: the template declares them, but no platform
    record can compute them (REP-05's budgeted/spent amounts have no source in the
    data model). They ride the same path/override machinery with a deterministic
    value of None, so a manual figure is stored, audited and printed exactly like an
    edited one — no second mechanism, and no justification demanded for supplying a
    number the platform never knew.
    """

    path: str
    label: str
    justify: bool = False
    kind: str = "number"  # number | text | list | evidence | rate | currency
    manual: bool = False
    minimum: Optional[int] = None  # rejected below this when a number is supplied


@dataclass(frozen=True)
class DerivedElement:
    """A figure the report computes from two of its own prefilled elements.

    REP-05 asks for "budget vs spent **with variance**". Variance cannot come from a
    facts builder: it depends on the *effective* values, and a manual or edited
    amount is only known at serialization time. So it is declared here and resolved
    where the prefilled rows are assembled.

    Not editable, and not overridable — there is nothing to justify about a
    subtraction, and letting it drift from its operands would make the report lie
    about its own arithmetic.
    """

    path: str
    label: str
    minus: tuple[str, str]  # (left, right) → left − right
    kind: str = "currency"


@dataclass(frozen=True)
class GridColumn:
    """One column of a prefill-grid. `justify` and `minimum` mean what they mean on
    a scalar element — a grid cell is edited through the same override machinery."""

    key: str
    label: str
    justify: bool = False
    kind: str = "text"  # text | number | currency | rate
    minimum: Optional[int] = None
    manual: bool = False  # no platform source; the author fills it in (REP-04)


@dataclass(frozen=True)
class PrefillGrid:
    """A table of prefilled rows (REP-02 `activities_table`, `program_performance`).

    `path` addresses the row list inside the facts document. A cell is addressed by
    extending it with the row index and the column key —
    `program_performance.rows.2.achieved` — which is a plain dotted path, so grid
    cells ride the *same* `prefill_overrides` mechanism as scalar elements and need
    no second concept. `row_label_key` names the column that titles a row in the UI
    and the audit metadata.
    """

    path: str
    label: str
    columns: tuple[GridColumn, ...]
    row_label_key: str = "label"
    help_text: str = ""

    def column(self, key: str) -> Optional[GridColumn]:
        return next((c for c in self.columns if c.key == key), None)


@dataclass(frozen=True)
class FieldGrid:
    """A grid the *author* types, row by row — REP-02's activities, performance and
    sign-off blocks, REP-05's next steps (W-REP-008).

    Unlike a `PrefillGrid`, no facts builder produces these rows: they arrive as a
    field worker's own answers (or are typed in the Studio) and live in
    `ReportInstance.field_grids[key]`. They are unreviewed assertions, so their
    numerals do **not** join the allowed set of the numeric post-check — a prose
    figure that only a field grid supports is flagged, and a reviewer justifies it
    deliberately or fixes it.
    """

    key: str
    label: str
    columns: tuple[GridColumn, ...]
    help_text: str = ""

    def column(self, key: str) -> Optional[GridColumn]:
        return next((c for c in self.columns if c.key == key), None)


@dataclass(frozen=True)
class Gate:
    """An approval/sign-off gate. Recording one is an audited action carrying the
    actor and the facts version — never an uploaded signature image (W-REP-004)."""

    key: str
    label: str


@dataclass(frozen=True)
class TemplateSpec:
    template: str
    label: str
    description: str
    cadence: str
    sections: tuple[Section, ...] = ()
    prefill: tuple[PrefillElement, ...] = ()
    derived: tuple[DerivedElement, ...] = ()
    grids: tuple[PrefillGrid, ...] = ()
    gates: tuple[Gate, ...] = ()
    scope_fields: tuple[str, ...] = field(default=())
    # Grid paths that must hold at least one row before the report may be reviewed —
    # REP-04's deliverables (≥1). A closure document with nothing to hand over is
    # not a document.
    requires_grid_rows: tuple[str, ...] = field(default=())
    # Anchors of which **exactly one** must be present (W-REP-008): REP-05 reports
    # on an Action Plan row, a Transition Road Map row, or an unplanned activity
    # named in free text — three ways to say what the report is about, never two at
    # once and never none.
    scope_any_of: tuple[str, ...] = field(default=())
    field_grids: tuple[FieldGrid, ...] = field(default=())
    # A roll-up (phase 38, W-REP-012) is generated over the period's approved
    # Activity Reports and accepts the roll-up scope — `communities[]`, `state`,
    # `lga` or `submitted_by` — instead of a single anchor. REP-01 and REP-02.
    rollup: bool = False

    def field_grid(self, key: str) -> Optional[FieldGrid]:
        return next((g for g in self.field_grids if g.key == key), None)

    @property
    def section_keys(self) -> tuple[str, ...]:
        return tuple(s.key for s in self.sections)

    @property
    def evidence_elements(self) -> tuple[PrefillElement, ...]:
        """The template's evidence-link elements — REP-01/REP-05 `mov`, REP-02
        `photos_materials`.

        The picker is driven off this rather than a per-template flag, so a template
        that declares no evidence element (REP-04's field spec has none) simply has no
        picker, and one that declares two gets two.
        """
        return tuple(e for e in self.prefill if e.kind == "evidence")

    def prefill_element(self, path: str) -> Optional[PrefillElement]:
        """Resolve an override path to the element that governs it.

        Scalar elements match exactly. A grid cell (`<grid path>.<index>.<column>`)
        resolves to a synthetic element carrying that column's rules, so the service
        layer validates and audits grid edits through one code path.
        """
        exact = next((e for e in self.prefill if e.path == path), None)
        if exact:
            return exact
        for grid in self.grids:
            prefix = f"{grid.path}."
            if not path.startswith(prefix):
                continue
            rest = path[len(prefix) :].split(".")
            if len(rest) != 2 or not rest[0].isdigit():
                continue
            column = grid.column(rest[1])
            if column is None:
                continue
            return PrefillElement(
                path=path,
                label=f"{column.label} (row {int(rest[0]) + 1} of {grid.label})",
                justify=column.justify,
                kind=column.kind,
                manual=column.manual,
                minimum=column.minimum,
            )
        return None


# --------------------------------------------------------------------------- #
# REP-01 — Weekly Reporting Template (ADD-REP §2)
# --------------------------------------------------------------------------- #
WEEKLY = TemplateSpec(
    template=ReportTemplate.WEEKLY,
    label="Weekly Report",
    description="The week rolled up from the field's approved activity reports — for the whole project, a state, an LGA, chosen communities or one officer.",
    # ADD-REP Open Item 2, closed in phase 38: the cadence is the ISO week; the scope
    # is the project, narrowable to a state, an LGA, communities or an officer.
    cadence="project_week",
    rollup=True,
    sections=(
        Section(
            "summary_of_activities", "Summary of activities", "What the field reported this week — the approved activity reports in the facts panel, each with its community, officer and figures."
        ),
        Section("community_feedback", "Community feedback", "What communities said, from the activity reports' narratives and the week's supervision-visit feedback rows."),
        Section("successes", "Successes", "What went well this week, as the activity reports tell it."),
        Section("challenges", "Challenges", "Obstacles encountered, from the activity reports' challenges sections and supervision challenges."),
        Section("recommendations_next_week", "Recommendations for next week", "What the team should do differently or next."),
        # The workbook's three free-text rows (W-REP-008): what the team set out to do,
        # what it says it reached, and the evidence it names. The `activities.*`,
        # `budget.*` and `participants.*` elements stay the deterministic half.
        Section("planned_target", "Planned target", "What the team set out to achieve this week, in its own words."),
        Section("target_achieved", "Target achieved", "What the team reports it reached — the facts panel holds the sums over the approved activity reports."),
        Section("means_of_verification", "Means of verification (MOV)", "The evidence named for this week; attach supervision visits and media through the evidence picker.", ai_draftable=False),
    ),
    prefill=(
        PrefillElement("locations_covered.names", "Locations covered", kind="list"),
        PrefillElement("sources.report_count", "Activity reports rolled up", justify=True),
        PrefillElement("activities.count", "Activities reported", justify=True),
        PrefillElement("activities.completed", "Activities completed", justify=True),
        PrefillElement("budget.amount_budgeted", "Amount budgeted (₦)", kind="currency", justify=True, minimum=0),
        PrefillElement("budget.amount_spent", "Amount spent (₦)", kind="currency", justify=True, minimum=0),
        PrefillElement("participants.total", "Participants reached", justify=True),
        PrefillElement("participants.by_sex.female", "Participants — female", justify=True),
        PrefillElement("participants.by_sex.male", "Participants — male", justify=True),
        PrefillElement("participants.special_need", "Participants with a special need", justify=True),
        PrefillElement("evidence", "Means of verification", kind="evidence"),
    ),
    derived=(DerivedElement("budget.variance", "Variance (₦)", minus=("budget.amount_budgeted", "budget.amount_spent")),),
    grids=(
        PrefillGrid(
            path="activities.rows",
            label="Activities reported this week",
            help_text="One row per approved activity report in scope, with the figures as reviewed. Editable with a justification.",
            row_label_key="activity",
            columns=(
                GridColumn("activity", "Activity"),
                GridColumn("community_name", "Community"),
                GridColumn("start_date", "Date"),
                GridColumn("status", "Status"),
                GridColumn("participants", "Participants", justify=True, kind="number", minimum=0),
                GridColumn("amount_spent", "Spent (₦)", justify=True, kind="currency", minimum=0),
                GridColumn("submitted_by", "Reported by"),
            ),
        ),
    ),
    gates=(Gate("approver", "Approving officer"),),
)


# --------------------------------------------------------------------------- #
# REP-05 — Activity Reporting Template (ADD-REP §2)
# --------------------------------------------------------------------------- #
ACTIVITY = TemplateSpec(
    template=ReportTemplate.ACTIVITY,
    label="Activity Report",
    description="One MON-01 activity: header, budget vs spent, GESI participants block, and the narrative around it.",
    cadence="activity",
    # One anchor, exactly one (W-REP-008): the report is about an Action Plan row
    # (`tracker_row`, MON-01), a Transition Road Map row (`transition_row`, MON-03),
    # or an activity nobody planned (`activity_title`). The facts builder headers
    # itself from whichever is present.
    scope_any_of=("tracker_row", "transition_row", "activity_title"),
    sections=(
        Section("intro_overview", "Introduction and overview", "What this activity was and why it ran."),
        Section("activity_brief", "Activity brief", "Objectives, target group and strategies."),
        Section("results_accomplishments", "Results and accomplishments", "What was achieved, against the participant figures in the facts panel."),
        Section("challenges_mitigation", "Challenges and mitigation", "Obstacles encountered and what was done about them."),
        Section("lessons_recommendations", "Lessons and recommendations", "What to carry into the next activity."),
        Section("unintended_outcomes", "Unintended outcomes", "Anything the activity produced that nobody planned for."),
        Section("means_of_verification", "Means of verification (MOV)", "The evidence named for this activity; attach the files through the evidence picker.", ai_draftable=False),
    ),
    prefill=(
        PrefillElement("header.activity", "Activity", kind="text"),
        PrefillElement("header.source", "Planned in", kind="text"),
        PrefillElement("header.start_date", "Start date", kind="text"),
        PrefillElement("header.end_date", "End date", kind="text"),
        PrefillElement("header.community_name", "Community", kind="text"),
        PrefillElement("header.lga", "LGA", kind="text"),
        PrefillElement("header.ward", "Ward", kind="text"),
        PrefillElement("header.activity_location", "Location", kind="text"),
        PrefillElement("header.status", "Status", kind="text"),
        PrefillElement("header.responsible", "Responsible", kind="text"),
        # No platform record holds a budget, so these are declared manual (₦, ≥ 0).
        PrefillElement("budget.amount_budgeted", "Amount budgeted (₦)", kind="currency", manual=True, minimum=0),
        PrefillElement("budget.amount_spent", "Amount spent (₦)", kind="currency", manual=True, minimum=0),
        # GESI — computed from attendance, editable with justification (REP-05).
        PrefillElement("gesi.total", "Participants — total", justify=True),
        PrefillElement("gesi.by_sex.female", "Participants — female", justify=True),
        PrefillElement("gesi.by_sex.male", "Participants — male", justify=True),
        PrefillElement("gesi.special_need", "Participants with a special need", justify=True),
        PrefillElement("gesi.without_special_need", "Participants without a special need", justify=True),
        # The workbook's 2×2: (non-)disability × sex (W-REP-008). Computed from the
        # same attendance rows; a field report's own counts land as justified edits.
        PrefillElement("gesi.matrix.non_disability.male", "Non-disability — male", justify=True),
        PrefillElement("gesi.matrix.non_disability.female", "Non-disability — female", justify=True),
        PrefillElement("gesi.matrix.disability.male", "Disability inclusion — male", justify=True),
        PrefillElement("gesi.matrix.disability.female", "Disability inclusion — female", justify=True),
        PrefillElement("evidence", "Means of verification", kind="evidence"),
    ),
    # REP-05: "amount_spent … ≥ 0; variance shown".
    derived=(DerivedElement("budget.variance", "Variance (₦)", minus=("budget.amount_budgeted", "budget.amount_spent")),),
    field_grids=(
        FieldGrid(
            "next_steps",
            "Next steps",
            (GridColumn("activity", "Activity"), GridColumn("dri", "DRI"), GridColumn("timeline", "Timeline")),
            help_text="What follows this activity, who is directly responsible, and by when.",
        ),
    ),
    gates=(Gate("approver", "Approving officer"),),
)


# --------------------------------------------------------------------------- #
# REP-02 — Monthly Narrative Report (ADD-REP §2)
# --------------------------------------------------------------------------- #
# The flagship narrative: two prefill-grids and five prose sections, closed by a
# sign-off block recorded as an audited approval action (never a signature image,
# W-REP-004). Since phase 38 the grids roll up the month's approved activity reports
# and the facts carry the month's approved weekly reports as narrative context.
MONTHLY = TemplateSpec(
    template=ReportTemplate.MONTHLY,
    label="Monthly Narrative Report",
    description="The month's approved activity reports as figures, the month's approved weekly reports as context, and the five-part narrative.",
    cadence="project_month",
    rollup=True,
    sections=(
        Section("introduction", "Introduction", "An overview of the month."),
        Section("outcomes", "Outcomes", "What the month achieved, against the sums over the approved activity reports and the weekly reports in the facts panel."),
        Section("challenges", "Challenges", "Obstacles encountered during the month."),
        Section("lessons_learned", "Lessons learned", "What the team now knows that it did not."),
        Section("recommendations_next_steps", "Recommendations and next steps", "What follows from this month."),
        # W-REP-008: the workbook's §4 narrative and §9 materials list, both free
        # text in the field; the `program_performance` prefill-grid below stays the
        # platform's own target-vs-achievement figures.
        Section("program_performance", "Program performance — narrative", "Set target versus achievement, in the author's words."),
        Section("photos_materials", "Photos and supporting materials", "The materials named for this month; attach the files through the evidence picker.", ai_draftable=False),
    ),
    prefill=(
        PrefillElement("basic_info.program_name", "Program name", kind="text"),
        PrefillElement("basic_info.reporting_month", "Reporting month", kind="text"),
        PrefillElement("basic_info.location", "Location", kind="text"),
        PrefillElement("basic_info.submission_date", "Submission date", kind="text", manual=True),
        PrefillElement("participants.total", "Participants reached", justify=True),
        PrefillElement("participants.by_sex.female", "Participants — female", justify=True),
        PrefillElement("participants.by_sex.male", "Participants — male", justify=True),
        PrefillElement("evidence", "Photos and materials", kind="evidence"),
    ),
    grids=(
        PrefillGrid(
            path="activities.rows",
            label="Activities this month",
            help_text="One row per approved activity report in the month and scope, with the participants as reviewed. Editable.",
            row_label_key="activity",
            columns=(
                GridColumn("activity", "Activity"),
                GridColumn("community_name", "Location"),
                GridColumn("start_date", "Date"),
                GridColumn("status", "Status"),
                GridColumn("participants", "Participants", justify=True, kind="number", minimum=0),
                GridColumn("activity_description", "Description"),
            ),
        ),
        PrefillGrid(
            path="program_performance.rows",
            label="Target vs achievement",
            help_text="Achieved figures are summed from the month's approved activity reports; targets are yours to set, with a justification.",
            row_label_key="indicator",
            columns=(
                GridColumn("indicator", "Indicator"),
                GridColumn("target", "Target", justify=True, kind="number", minimum=0),
                GridColumn("achieved", "Achieved", justify=True, kind="number", minimum=0),
            ),
        ),
    ),
    field_grids=(
        FieldGrid(
            "activities",
            "Program activities (as reported)",
            (
                GridColumn("activity", "Activity"),
                GridColumn("date", "Date"),
                GridColumn("location", "Location"),
                GridColumn("participants", "Participants", kind="number", minimum=0),
                GridColumn("description", "Description"),
            ),
            help_text="The activities the author listed. The prefilled grid above is the roll-up of the month's approved activity reports.",
        ),
        FieldGrid(
            "program_performance",
            "Targets vs achievement (as reported)",
            (GridColumn("indicator", "Indicator"), GridColumn("target", "Target"), GridColumn("achieved", "Achieved")),
        ),
        FieldGrid(
            "sign_off",
            "Sign-off (as reported)",
            (GridColumn("name", "Name"), GridColumn("role", "Role"), GridColumn("date", "Date")),
            help_text="Who signed the field copy. The report's own sign-off gate is recorded on approval.",
        ),
    ),
    # REP-02 `sign_off`: name, role, date — recorded, not drawn.
    gates=(Gate("sign_off", "Sign-off"),),
)


# --------------------------------------------------------------------------- #
# REP-04 — Program Handover Form (ADD-REP §2)
# --------------------------------------------------------------------------- #
# The transition-phase closure document. Two gates must both be recorded before
# the instance finalizes, and it is then immutable (W-REP-004) — the DIP sign-off
# pattern, enforced server-side by the shared lifecycle.
HANDOVER = TemplateSpec(
    template=ReportTemplate.HANDOVER,
    label="Program Handover Form",
    description="Transition-phase closure: key objectives, the deliverables grid, and both signatories' acknowledgement.",
    cadence="handover",
    sections=(Section("key_objectives", "Key handover objectives", "What this handover transfers, from the milestones in the facts panel."),),
    prefill=(
        PrefillElement("basic_info.program_name", "Program name", kind="text"),
        PrefillElement("basic_info.location", "Location", kind="text"),
        PrefillElement("deliverables.count", "Deliverables"),
        PrefillElement("deliverables.completed_count", "Completed deliverables"),
    ),
    grids=(
        PrefillGrid(
            path="deliverables.rows",
            label="Deliverables",
            help_text="Auto-suggested from the MON-03 transition tracker (which MOB-18's roadmap seeds). Receiving institution, handover date and notes are yours to fill in.",
            row_label_key="deliverable",
            columns=(
                GridColumn("deliverable", "Deliverable"),
                GridColumn("community_name", "Community"),
                GridColumn("status", "Status"),
                GridColumn("responsible_person", "Responsible person"),
                GridColumn("receiving_institution", "Receiving institution", manual=True),
                GridColumn("handover_date", "Handover date", manual=True),
                GridColumn("notes", "Notes", manual=True),
            ),
        ),
    ),
    # REP-04 `acknowledgement`: both signatories sign before the form finalizes.
    gates=(Gate("handing_over", "Handing-over signatory"), Gate("receiving", "Receiving signatory")),
    requires_grid_rows=("deliverables.rows",),
)


# --------------------------------------------------------------------------- #
# Project Synthesis Report (W-REP-011) — not a workbook template
# --------------------------------------------------------------------------- #
# A Studio-only document drafted over the *approved field reports* of one project
# and period (plus the platform facts they cite). Its facts document is the
# digest of those reports, so every section is AI-draftable and every numeral in
# the prose still has to exist in that digest (W-REP-003). The create-time filter
# (which templates, which community/LGA/state/submitter) lives in `scope`.
PROJECT_SYNTHESIS = TemplateSpec(
    template=ReportTemplate.PROJECT_SYNTHESIS,
    label="Project Synthesis Report",
    description="One narrative over all the approved field reports of a project and period — drafted with AI from the reports themselves, then edited and approved like any report.",
    cadence="synthesis",
    sections=(
        Section("executive_summary", "Executive summary", "One paragraph: what the period delivered across the reports in the facts panel."),
        Section("activities_overview", "Activities overview", "What was done, where, and by whom — attributed to the communities and periods the reports name."),
        Section("performance", "Performance against targets", "Targets versus achievement, only from figures the reports and platform facts carry."),
        Section("community_feedback", "Community feedback", "What communities said, as the field reports recorded it."),
        Section("challenges", "Challenges", "Obstacles the reports raise, grouped, with where they were raised."),
        Section("lessons", "Lessons learned", "What the reports say worked and did not."),
        Section("recommendations", "Recommendations", "What follows for the next period."),
    ),
    prefill=(
        PrefillElement("basic_info.program_name", "Program name", kind="text"),
        PrefillElement("basic_info.period", "Period", kind="text"),
        PrefillElement("sources.report_count", "Field reports synthesised"),
        PrefillElement("sources.reports_omitted", "Field reports omitted (digest budget)"),
    ),
    gates=(Gate("approver", "Approving officer"),),
)


TEMPLATES: dict[str, TemplateSpec] = {
    WEEKLY.template: WEEKLY,
    ACTIVITY.template: ACTIVITY,
    MONTHLY.template: MONTHLY,
    HANDOVER.template: HANDOVER,
    PROJECT_SYNTHESIS.template: PROJECT_SYNTHESIS,
}


def spec(template: str) -> Optional[TemplateSpec]:
    return TEMPLATES.get(template)


#: The order the Studio shows the cards in (phase 38): the Activity Report first —
#: it is what the field files and what the two roll-ups are generated from — then
#: the roll-ups in cadence order, then the AI synthesis, then the closure document.
#: Deliberately not the enum's order, so a card can move without a `choices`
#: migration; any template missing from this tuple is appended in enum order.
GALLERY_ORDER = (ReportTemplate.ACTIVITY, ReportTemplate.WEEKLY, ReportTemplate.MONTHLY, ReportTemplate.PROJECT_SYNTHESIS, ReportTemplate.HANDOVER)


def gallery() -> list[dict]:
    """The Reports Studio gallery (W-REP-001). Every template in the catalogue is
    listed in `GALLERY_ORDER`; the ones without a spec yet render as unavailable
    rather than being hidden, so the component's shape is visible from the first
    release."""
    labels = dict(ReportTemplate.choices)
    ordered = [code for code in GALLERY_ORDER if code in labels] + [code for code in labels if code not in GALLERY_ORDER]
    out = []
    for code in ordered:
        label = labels[code]
        declared = TEMPLATES.get(code)
        out.append(
            {
                "template": code,
                "label": declared.label if declared else label,
                "catalogue_label": label,
                "description": declared.description if declared else "Arrives in a later phase.",
                "cadence": declared.cadence if declared else "",
                "available": declared is not None,
                # Anchors the create dialog must collect before the instance exists.
                "scope_fields": list(declared.scope_fields) if declared else [],
                "scope_any_of": list(declared.scope_any_of) if declared else [],
                "rollup": bool(declared.rollup) if declared else False,
                "field_grids": [{"key": g.key, "label": g.label, "columns": [{"key": c.key, "label": c.label, "kind": c.kind} for c in g.columns]} for g in (declared.field_grids if declared else ())],
                "section_count": len(declared.sections) if declared else 0,
                "gates": [{"key": g.key, "label": g.label} for g in (declared.gates if declared else ())],
            }
        )
    return out


def blank_section_body() -> dict:
    """A fresh section body — the one definition of the shape.

    ADD-REP §1.1: 'instances without the AI tier: identical flow, prose sections
    start empty'. The AI provenance fields are present and empty on every instance,
    tier or no tier, because they are what an approved report is asked to account
    for (P-QA-7) and a missing key is a worse answer than an empty one:

      `ai_drafted`         a model wrote the first version of this text
      `model_tag`          which model, pinned at draft time
      `prompt_version`     which instruction set (ai_gateway.prompts)
      `facts_version`      the facts the draft was grounded in
      `edited_after_draft` a human has since rewritten some of it — provenance,
                           not absolution: `ai_drafted` stays true
      `ai_job`             the in-flight/finished job this section is collecting

    And, since W-REP-008, the field-capture provenance on the same footing:

      `field_authored`            the first version of this text was typed by a
                                  field worker on the handset
      `submitted_text`            that text exactly as it arrived, kept so a
                                  reviewer's edit can always be compared with it
      `edited_after_submission`   a reviewer has since changed it — provenance,
                                  not absolution: `field_authored` stays true
    """
    return {
        "text": "",
        "field_authored": False,
        "submitted_text": "",
        "edited_after_submission": False,
        "ai_drafted": False,
        "model_tag": "",
        "prompt_version": "",
        "facts_version": 0,
        "drafted_at": "",
        "edited_after_draft": False,
        "ai_job": {},
        "flags": [],
        "justifications": [],
    }


def blank_sections(template_spec: TemplateSpec) -> dict:
    return {s.key: blank_section_body() for s in template_spec.sections}
