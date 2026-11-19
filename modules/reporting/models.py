"""
Exports (PDF/CSV/XLSX/JPEG), dashboard aggregates, and the narrative-report
lifecycle (W-SYS-030..032, W-DASH-*, W-REP-001..005).

ExportJob tracks an asynchronous tabular export (W-SYS-031): large list exports
render in a Celery task, store the file to MinIO, and expose a download link the
client polls for.

ReportInstance + ReportFacts are the Reporting component's spine (ADD-REP §1.1):
an instance carries the human-authored body, and each facts assembly is written
as a new **immutable** ReportFacts version so an approved report's provenance —
which numbers it was written against — can never be rewritten (P-QA-7).

PaymentSheet + PaymentRow are the REP-03 operational record (W-REP-006): the one
place in the platform holding financial PII, prefilled from a committed attendance
session and reachable only through `manage_payments`.

All models inherit ModelMixin (UUIDv7 pk).
"""

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models

from common.mixins import ModelMixin
from common.validators import validate_ng_phone_number, validate_nuban
from monitoring.enums import ActivitySource

from .enums import (
    ExportFormat,
    ExportStatus,
    FactsState,
    PaymentExtractPageState,
    PaymentExtractState,
    PaymentSheetSource,
    PaymentSheetStatus,
    ReportSource,
    ReportState,
    ReportTemplate,
)


class ExportJob(ModelMixin):
    resource = models.CharField(max_length=64)  # e.g. "communities"
    export_format = models.CharField(max_length=8, choices=ExportFormat.choices, default=ExportFormat.CSV)
    status = models.CharField(max_length=16, choices=ExportStatus.choices, default=ExportStatus.PENDING, db_index=True)
    filters = models.JSONField(default=dict, blank=True)
    row_count = models.PositiveIntegerField(default=0)
    download_key = models.CharField(max_length=512, blank=True)  # MinIO object key
    error = models.CharField(max_length=500, blank=True)
    # Renderer-specific facts about what the job produced — a bundle records
    # `{included, skipped_unapproved, capped}` so the client can say what the zip
    # holds and what it deliberately left out (W-REP-010).
    meta = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return f"export {self.resource} ({self.export_format}) — {self.status}"


class ReportInstance(ModelMixin):
    """One narrative report being authored (W-REP-001).

    The body splits three ways, and the split is the whole design:

      * `sections` — the human-authored (later AI-drafted) prose, one entry per
        section declared in `templates_registry`:
        `{text, ai_drafted, model_tag, flags[], justifications[]}`. Phase 19 only
        ever writes `ai_drafted: false`; phase 22 starts writing `true` and a
        model tag, and nothing else here changes.
      * prefilled elements are **not stored** — they are read from the current
        ReportFacts version at serialization time, so the deterministic value is
        by construction always the facts value.
      * `prefill_overrides` — the manager's edits to those prefilled elements
        (W-REP-005), each retaining `{path, deterministic_value, edited_value,
        justification, actor, at}`. Provenance is kept, not overwritten.

    `scope` holds the template-specific anchor (community, tracker activity, …)
    on top of the project + period every template carries; the weekly cadence is
    per project per week (ADD-REP Open Item 2).
    """

    template = models.CharField(max_length=32, choices=ReportTemplate.choices, db_index=True)
    project = models.ForeignKey("projects.Project", on_delete=models.CASCADE, related_name="report_instances")
    period_start = models.DateField()
    period_end = models.DateField()
    scope = models.JSONField(default=dict, blank=True)
    state = models.CharField(max_length=16, choices=ReportState.choices, default=ReportState.DRAFTING, db_index=True)
    title = models.CharField(max_length=255, blank=True)
    prepared_by = models.CharField(max_length=255, blank=True)  # REP-01 `prepared_by`: session user, editable
    sections = models.JSONField(default=dict, blank=True)
    prefill_overrides = models.JSONField(default=list, blank=True)
    # --- W-REP-008: where the report came from, and the field-capture anchors. ---
    source = models.CharField(max_length=16, choices=ReportSource.choices, default=ReportSource.WEB, db_index=True)
    # Denormalized from `scope.community` so the field-report list can filter by
    # state/LGA/community and `identity.scope_queryset` can walk to the geo columns.
    community = models.ForeignKey("projects.Community", on_delete=models.SET_NULL, null=True, blank=True, related_name="report_instances")
    # Soft reference to the `workflow.Submission` this report mirrors (the
    # PaymentSheet.attendance_session_id precedent — no FK across the module seam).
    submission_id = models.UUIDField(null=True, blank=True, unique=True)
    submitted_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="submitted_reports")
    # The worker's own grid rows (monthly activities / performance / sign-off,
    # activity next steps): `{key: [row, …]}`. Distinct from prefill grids, whose
    # rows are the facts'; these are unreviewed author assertions and do not ground
    # prose numerals in the post-check.
    field_grids = models.JSONField(default=dict, blank=True)
    # W-REP-011: the AI "enhanced narrative" of a field report — never overwrites
    # `sections`. `{status, model_tag, prompt_version, facts_version, sections: {…}}`.
    enhancement = models.JSONField(default=dict, blank=True)
    superseded_by_id = models.UUIDField(null=True, blank=True)
    # [{gate, user, user_name, at, facts_version}] — sign-offs as audited data, never images (W-REP-004).
    approvals = models.JSONField(default=list, blank=True)
    current_facts_version = models.PositiveIntegerField(default=0)
    facts_state = models.CharField(max_length=16, choices=FactsState.choices, default=FactsState.PENDING)
    # {step, steps_total, step_label, started_at, finished_at} — the Studio's progress bar (FR-W-070).
    facts_progress = models.JSONField(default=dict, blank=True)
    facts_error = models.CharField(max_length=500, blank=True)

    class Meta:
        ordering = ["-period_start", "-created_at"]
        indexes = [
            models.Index(fields=["template", "project", "period_start"]),
            models.Index(fields=["project", "state"]),
            models.Index(fields=["source", "state"]),
            models.Index(fields=["community", "template"]),
        ]

    def __str__(self) -> str:
        return f"{self.get_template_display()} {self.period_start}–{self.period_end}"


class ReportComment(ModelMixin):
    """A reviewer's remark on a report (W-REP-009).

    Discussion, not mutation: a comment never changes the report's text or state,
    which is why it is allowed on an approved report too. Deleting one is a
    soft-delete by its author (the thread keeps its shape; the audit keeps the
    body). `section_key` anchors it to one section, or is blank for the whole report.
    """

    report = models.ForeignKey(ReportInstance, on_delete=models.CASCADE, related_name="comments")
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="report_comments")
    body = models.TextField()
    section_key = models.CharField(max_length=64, blank=True)
    deleted_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["created_at", "id"]
        indexes = [models.Index(fields=["report", "created_at"])]

    def __str__(self) -> str:
        return f"comment on {self.report_id} by {self.author_id}"


class ImmutableFactsError(Exception):
    """Raised when something tries to mutate a persisted ReportFacts row."""


class ReportFacts(ModelMixin):
    """One immutable facts document for a report (W-REP-002).

    Deterministic SQL per template produces `document`; regeneration never edits a
    row, it writes version n+1 so the diff between versions is computable and an
    approved report's stamped version stays exactly what the approver read. The
    `save()` guard makes that a database-level invariant rather than a convention.
    """

    report = models.ForeignKey(ReportInstance, on_delete=models.CASCADE, related_name="facts_versions")
    version = models.PositiveIntegerField()
    builder_version = models.CharField(max_length=64)
    built_at = models.DateTimeField()
    document = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["-version"]
        constraints = [models.UniqueConstraint(fields=["report", "version"], name="uniq_report_facts_version")]
        indexes = [models.Index(fields=["report", "version"])]

    def save(self, *args, **kwargs):
        """Insert-only. A persisted facts document is history, not state."""
        if not self._state.adding:
            raise ImmutableFactsError(f"ReportFacts {self.pk} is immutable — regenerate to create version {self.version + 1}.")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ImmutableFactsError(f"ReportFacts {self.pk} is immutable and cannot be deleted.")

    def clean(self):
        if self.version < 1:
            raise ValidationError({"version": "Facts versions start at 1."})

    def __str__(self) -> str:
        return f"facts v{self.version} <report {self.report_id}>"


class PaymentSheet(ModelMixin):
    """REP-03 — a participant payment disbursement sheet for one activity.

    The attendance session is held as a **soft UUID reference**, not an FK: the
    session belongs to `monitoring`, and reporting sits above it in the layering, so
    the link is resolved through `AttendanceService` (W-BE-001). It is `unique`
    because two sheets over one session are two disbursement records for the same
    people — a financial control worth enforcing in the schema rather than in a
    service check that a retry can race.

    The activity header (title, location, dates) is **copied** from the session at
    creation. That is deliberate denormalization: a disbursement record must keep
    reading as it did when it was paid, even if someone later corrects the session's
    title. The attendee-level equivalents live on PaymentRow for the same reason.

    Since W-REP-013 a sheet may also arrive **from the field**, before its attendance
    exists. Such a sheet is held with `attendance_session_id` null — which is why the
    column is nullable now — and Postgres treats NULLs as distinct, so the uniqueness
    that matters (one sheet per session) still holds for every sheet that has one.
    The activity **anchor** (`activity_source` + `activity_row_id`) is what a held
    sheet is matched by when the session finally commits, so it is stored even when
    the session reference is not.
    """

    attendance_session_id = models.UUIDField(null=True, blank=True, unique=True)
    project = models.ForeignKey("projects.Project", on_delete=models.SET_NULL, null=True, blank=True, related_name="payment_sheets")
    community_id = models.UUIDField(null=True, blank=True)
    activity_title = models.CharField(max_length=255)
    activity_location = models.CharField(max_length=255, blank=True)
    activity_start = models.DateField(null=True, blank=True)
    activity_end = models.DateField(null=True, blank=True)
    # Which activity this sheet pays for (W-MON-04-040) — the same pair MON-04 stores
    # on a session, and how a held sheet finds the attendance it is waiting for.
    activity_source = models.CharField(max_length=32, choices=ActivitySource.choices, default=ActivitySource.UNPLANNED)
    activity_row_id = models.UUIDField(null=True, blank=True, db_index=True)
    status = models.CharField(max_length=24, choices=PaymentSheetStatus.choices, default=PaymentSheetStatus.DRAFT, db_index=True)
    source = models.CharField(max_length=16, choices=PaymentSheetSource.choices, default=PaymentSheetSource.WEB, db_index=True)
    # Soft ref to the workflow.Submission a field sheet arrived on (the ReportInstance
    # precedent) — how the worker is told what happened to what they filed.
    submission_id = models.UUIDField(null=True, blank=True, unique=True)
    # {checked_at, session, payee_count, attendee_count, matched, outcome,
    #  unmatched: [{position, full_name, code, message}]} — the verdict of matching
    # this sheet's payees against its activity's attendance, kept so finance reads a
    # reason rather than a status.
    validation = models.JSONField(default=dict, blank=True)
    notes = models.CharField(max_length=500, blank=True)
    # [{user, user_name, at}] — who froze the sheet (single-role for v1, ADD-REP Open Item 3).
    finalized_by = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["project", "status"]),
            models.Index(fields=["status", "community_id"]),
            models.Index(fields=["activity_source", "activity_row_id"]),
        ]

    def __str__(self) -> str:
        return f"payment sheet — {self.activity_title} ({self.status})"


class PaymentExtract(ModelMixin):
    """REP-03 path (c) — one photographed payment sheet on its way to becoming a
    PaymentSheet (W-REP-014, M-REP-009).

    The mirror of `monitoring.AttendanceExtract`, and it exists for the same reason:
    what the *model read* and what was *committed* have to be separate things, so the
    diff between them survives and "how accurate is this" has an answer rather than an
    estimate. On this sheet that record is worth more than on an attendance sheet,
    because the cells it holds are bank details.

    Nothing here is a payment. Dashboards, exports and disbursement read `PaymentSheet`,
    which a reviewer's commit produces; a rejected extract produces nothing at all and
    is kept with its reason, because somebody photographed a page and needs to know it
    was not usable.

    The activity anchor rides along (W-MON-04-040) so the sheet a reviewer commits is
    matched against the attendance for the *same* activity — the control the field leg
    established, applied to the paper route.

    Since phase 41 an extract is a **bundle of pages** (`PaymentExtractPage`), not one
    photograph, because a real disbursement runs to continuation sheets: the Dambam WDC
    deployment that prompted this is 160 payees over sixteen of them. Sixteen extracts
    meant sixteen `PaymentSheet` rows for one disbursement, and — since `_open_sessions`
    excludes a session another sheet has claimed and the activity has one session —
    fifteen of them held in `awaiting_attendance` for ever. One hundred and fifty people
    who could not be paid by the route built to pay them. One bundle, one sheet, matched
    once.
    """

    project = models.ForeignKey("projects.Project", on_delete=models.SET_NULL, null=True, blank=True, related_name="payment_extracts")
    community_id = models.UUIDField(null=True, blank=True)

    # The header the worker supplies at the venue: a photographed sheet's own header is
    # prose in a dozen handwritings, and asking the model for it would add
    # transcription risk to fields the person holding the paper already knows.
    activity_title = models.CharField(max_length=255)
    activity_location = models.CharField(max_length=255, blank=True)
    activity_start = models.DateField(null=True, blank=True)
    activity_end = models.DateField(null=True, blank=True)
    activity_source = models.CharField(max_length=32, choices=ActivitySource.choices, default=ActivitySource.UNPLANNED)
    activity_row_id = models.UUIDField(null=True, blank=True, db_index=True)

    state = models.CharField(max_length=20, choices=PaymentExtractState.choices, default=PaymentExtractState.UPLOADED, db_index=True)

    # [{row_id, page, page_number, index, cells: {col: {value, confidence, extracted,
    #  edited}}, visited_at}] — ordered by `(page_number, index)`, the bundle read front
    # to back, so the reviewer's grid runs in the same order as the serial numbers on
    # the paper.
    cells = models.JSONField(default=list, blank=True)
    # {stated_total: {value, confidence}, stated_amount: {value, confidence}} — the two
    # totals printed at the foot of the page, which the validators check the rows
    # against **when the form prints them**. The real Dambam bundle prints neither, on
    # any of its sixteen pages, which is why they were always optional and why phase 41
    # leans on the serial-number sequence instead.
    header = models.JSONField(default=dict, blank=True)
    # [{id, code, severity, row_id, column, message, visited_at}]
    flags = models.JSONField(default=list, blank=True)

    # Provenance (P-QA-7): which model read the bundle, under which prompt. Pinned at
    # extraction time and never re-read from settings — a payment committed last month
    # must keep naming the model that read it. Since phase 41 the per-page job is on
    # `PaymentExtractPage`; these hold the bundle's summary.
    model_tag = models.CharField(max_length=128, blank=True)
    prompt_version = models.CharField(max_length=128, blank=True)
    job_id = models.UUIDField(null=True, blank=True)  # soft ref to ai_gateway.AIDraftJob — page 1's, kept for pre-41 rows
    preprocessing = models.JSONField(default=dict, blank=True)
    error = models.CharField(max_length=500, blank=True)

    # {user, user_name, at} — who took responsibility for the money on this page.
    reviewed_by = models.JSONField(default=dict, blank=True)
    # {rows_extracted, rows_committed, cells_edited, changes: [{row, column, from, to}]}
    commit_diff = models.JSONField(default=dict, blank=True)
    committed_sheet = models.OneToOneField(PaymentSheet, on_delete=models.SET_NULL, null=True, blank=True, related_name="extract")
    rejection_reason = models.CharField(max_length=500, blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["community_id", "state"]), models.Index(fields=["state", "created_at"])]

    def __str__(self) -> str:
        return f"Payment extract {self.activity_title} — {self.state}"


class PaymentExtractPage(ModelMixin):
    """One photographed page of a payment bundle (phase 41).

    `monitoring.AttendanceExtractPage`, mirrored — the page is the unit of work because
    it is what fails and what gets re-photographed, and fifteen reviewed transcriptions
    must not be the price of one bad photograph.

    Its rows live on the parent's `cells`, keyed back by `page`, because the checks that
    matter on a bundle span pages: the same payee and account on sheet 3 and sheet 11,
    and a serial-number gap where a page went missing. Rows partitioned per page could
    see neither, and on a form that prints no totals they are the only completeness
    evidence there is.
    """

    extract = models.ForeignKey(PaymentExtract, on_delete=models.CASCADE, related_name="pages")
    # 1-based, and the **bundle's** order rather than the paper's: the Dambam sheets
    # carry handwritten corner numbers that disagree with the order they were scanned in
    # (its sixteenth page is marked "9"), so the corner is not read and not trusted.
    page_number = models.PositiveIntegerField(default=1)
    # Soft reference to the media_svc object (P-ADR-008 — the image is never copied
    # into this table, only signed for on demand).
    source_image_id = models.UUIDField()
    state = models.CharField(max_length=20, choices=PaymentExtractPageState.choices, default=PaymentExtractPageState.UPLOADED, db_index=True)

    # Per-page provenance (P-QA-7), so "which model read row 137" has a page to answer
    # from even after page 14 alone was re-photographed and re-read.
    job_id = models.UUIDField(null=True, blank=True)  # soft ref to ai_gateway.AIDraftJob
    model_tag = models.CharField(max_length=128, blank=True)
    prompt_version = models.CharField(max_length=128, blank=True)
    preprocessing = models.JSONField(default=dict, blank=True)
    error = models.CharField(max_length=500, blank=True)

    class Meta:
        ordering = ["page_number", "created_at"]
        constraints = [models.UniqueConstraint(fields=["extract", "page_number"], name="uniq_payment_extract_page_number")]

    def __str__(self) -> str:
        return f"page {self.page_number} of payment extract {self.extract_id}"


class PaymentRow(ModelMixin):
    """One payable participant on a REP-03 sheet — relational, never JSONB.

    Financial PII belongs in typed columns: the account number carries a field-level
    validator, masking is applied per column, and a row is queryable for the audit
    questions finance will actually ask. `attendee_id` is the soft reference back to
    the `monitoring.AttendanceRow` it was prefilled from.

    An attendee who is not paid is **excluded with a reason**, never deleted
    (FR-W-071 alternate flow) — the sheet must stay a complete account of the
    session it was built from.
    """

    sheet = models.ForeignKey(PaymentSheet, on_delete=models.CASCADE, related_name="rows")
    attendee_id = models.UUIDField(null=True, blank=True)
    position = models.PositiveIntegerField(default=0)
    # Auto from the session (REP-03 'name, designation auto from session').
    full_name = models.CharField(max_length=255)
    # The eHA payment form prints Gender, and a paper sheet whose attendance has not
    # arrived is the one record that has nowhere else to get it from (phase 41). Option
    # code from the `sex` list, as on `monitoring.AttendanceRow`.
    sex = models.CharField(max_length=64, blank=True)
    designation = models.CharField(max_length=255, blank=True)
    phone = models.CharField(max_length=20, blank=True, validators=[validate_ng_phone_number])
    account_name = models.CharField(max_length=255, blank=True)
    account_number = models.CharField(max_length=10, blank=True, validators=[validate_nuban])
    bank_name = models.CharField(max_length=255, blank=True)
    amount = models.PositiveIntegerField(default=0)  # ₦, integer (REP-03: 'amount (integer ₦)')
    signature_present = models.BooleanField(default=False)
    excluded = models.BooleanField(default=False)
    exclusion_reason = models.CharField(max_length=255, blank=True)

    class Meta:
        ordering = ["position", "created_at"]
        indexes = [models.Index(fields=["sheet", "position"])]

    def __str__(self) -> str:
        return f"{self.full_name} — ₦{self.amount}"


class ActivityPhoto(ModelMixin):
    """A photograph a field officer took of the activity itself (phase 49).

    Not a form answer and not a MOV: an Activity Report's pictures are *illustration*
    of what happened — the meeting, the venue, the crowd — and they print in the
    report's "Activity pictures" section. They travel outside `/sync/batch` exactly as
    a photographed attendance sheet does (sync contract §7.18, after §7.7's precedent):
    media never rides in a push record.

    Two anchors, because two surfaces ask two questions:

      * `submission_id` — *which report are these the pictures of?* The REP-05
        submission the device filed them with, resolved from the push record's
        `client_uuid` when the photo is handed in. The export reads this.
      * `activity_source` + `activity_row_id` — *what has this activity looked like?*
        The same pair `AttendanceSession` and `PaymentSheet` carry, so a plan row's
        gallery collects every picture of its activity across every report filed
        against it.

    `(submission_id, media_id)` is unique so a retried upload is a no-op.
    """

    project = models.ForeignKey("projects.Project", on_delete=models.SET_NULL, null=True, blank=True, related_name="activity_photos")
    community_id = models.UUIDField(db_index=True)
    media_id = models.UUIDField()
    # Soft reference to the `workflow.Submission` (the ReportInstance.submission_id precedent).
    submission_id = models.UUIDField(null=True, blank=True, db_index=True)
    report_client_uuid = models.UUIDField(null=True, blank=True)
    activity_title = models.CharField(max_length=255, blank=True)
    activity_source = models.CharField(max_length=32, choices=ActivitySource.choices, default=ActivitySource.UNPLANNED)
    activity_row_id = models.UUIDField(null=True, blank=True, db_index=True)
    caption = models.CharField(max_length=500, blank=True)
    position = models.PositiveIntegerField(default=0)
    taken_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["position", "created_at"]
        constraints = [models.UniqueConstraint(fields=["submission_id", "media_id"], name="uniq_activity_photo_submission_media")]
        indexes = [models.Index(fields=["activity_source", "activity_row_id"])]

    def __str__(self) -> str:
        return f"activity photo {self.media_id} — {self.activity_title or self.activity_source}"
