"""TextChoices for reporting. Never inline string constants in models."""

from django.db import models


class ExportFormat(models.TextChoices):
    CSV = "csv", "CSV"
    XLSX = "xlsx", "XLSX"
    PDF = "pdf", "PDF"
    JPEG = "jpeg", "JPEG"
    # `docx` is streamed per report (never an ExportJob); `zip` is the bulk bundle
    # of field-report .docx files (W-REP-010).
    DOCX = "docx", "Word (.docx)"
    ZIP = "zip", "Zip bundle"


class ExportStatus(models.TextChoices):
    PENDING = "pending", "Pending"
    PROCESSING = "processing", "Processing"
    DONE = "done", "Done"
    FAILED = "failed", "Failed"


class ReportTemplate(models.TextChoices):
    """The four narrative templates of the Reporting component (ADD-REP §1).

    Only WEEKLY has a facts builder + section registry in phase 19; phase 20 adds
    the rest by extending `templates_registry` and `facts.FACTS_BUILDERS` — the
    lifecycle in `services.ReportService` is template-agnostic and does not change.
    """

    WEEKLY = "weekly", "Weekly Report"
    ACTIVITY = "activity", "Activity Report"
    MONTHLY = "monthly", "Monthly Narrative Report"
    HANDOVER = "handover", "Program Handover Form"
    # W-REP-011: an AI-drafted synthesis over the approved field reports of one
    # project and period. Not a workbook template — a Studio-only document whose
    # facts are the field reports themselves plus the platform facts they cite.
    PROJECT_SYNTHESIS = "project_synthesis", "Project Synthesis Report"


class ReportSource(models.TextChoices):
    """Where a ReportInstance came from (W-REP-008).

    `web` is authored in the Studio from prefilled facts; `field` arrived on the
    sync API as a worker's own words (rep01/rep02/rep05) and is *reviewed* in the
    Studio; `synthesis` is generated over approved field reports. The lifecycle is
    the same for all three — the source decides what the reviewer is looking at.
    """

    WEB = "web", "Authored on the web"
    FIELD = "field", "Captured in the field"
    SYNTHESIS = "synthesis", "AI synthesis"


class ReportState(models.TextChoices):
    """ReportInstance lifecycle (W-REP-004). Forward-only: an approved report is
    the official-pool artifact and never returns to drafting."""

    DRAFTING = "drafting", "Drafting"
    IN_REVIEW = "in_review", "In review"
    APPROVED = "approved", "Approved"
    # Terminal, and never a user verb: a field report reaches it only when the
    # worker pushes a correction (`supersedes`, sync contract §7.6) before anyone
    # approved it. Nothing leaves `approved`, nothing leaves `superseded`.
    SUPERSEDED = "superseded", "Superseded by a correction"


class FactsState(models.TextChoices):
    """Facts-assembly progress for the instance (FR-W-070 step 1). The build runs
    in a Celery task; the Studio polls this while the progress bar is up."""

    PENDING = "pending", "Queued"
    BUILDING = "building", "Building"
    READY = "ready", "Ready"
    FAILED = "failed", "Failed"


class PaymentSheetStatus(models.TextChoices):
    """REP-03 Payment Sheet lifecycle (W-REP-006, W-REP-013).

    `draft` is the working document finance fills in; `finalized` is the disbursement
    record and is frozen. ADD-REP Open Item 3 leaves second-person approval
    undecided — if eHA finance requires it, it lands as a state between those two
    without touching either model.

    The other two exist because a sheet can now arrive **from the field** (M-REP-008)
    before the attendance it must be checked against:

      * `awaiting_attendance` — the sheet is here, its activity's attendance is not.
        Held rather than refused, because the attendance usually arrives a few
        minutes later (a paper sheet still in review, or another device's capture),
        and making a worker re-file for that would be punishing them for the order
        two uploads happened to complete in. Validated automatically the moment the
        session commits.
      * `rejected` — the attendance arrived and does not cover the sheet's payees.
        Kept, with the reasons on `validation`, so finance can see *why* rather than
        finding a sheet silently gone; the worker reads the same verdict in their
        outcomes and re-files.

    Not forward-only any more, and only in one place: a `rejected` sheet that a later
    `revalidate` finds clean reopens to `draft`. Nothing else moves backwards.
    """

    AWAITING_ATTENDANCE = "awaiting_attendance", "Awaiting attendance"
    DRAFT = "draft", "Draft"
    REJECTED = "rejected", "Rejected"
    FINALIZED = "finalized", "Finalized"


class PaymentSheetSource(models.TextChoices):
    """How a payment sheet came into being — provenance, never eligibility.

    A `web` sheet is prefilled from a session finance picked, so it is valid by
    construction. A `field` sheet was typed at the venue and has to be matched
    against the attendance for its activity before anybody is paid. Both end up the
    same kind of disbursement record; the difference is which checks it went through
    and who to tell when one fails.
    """

    WEB = "web", "Built on the web"
    FIELD = "field", "Filed from the field"
    # Transcribed from a photograph of the paper sheet (W-REP-014). Distinct from
    # `field` because there is no submission behind it to mirror a verdict onto, and
    # because a reviewer's eye stands between the page and the record — which is worth
    # being able to tell apart when the accuracy of the paper route is questioned.
    PAPER = "paper", "Transcribed from a photographed sheet"


class FlagStatus(models.TextChoices):
    """Numeric post-check flag state (W-REP-003). `OPEN` blocks approval; a
    justified override does not (the justification is audited)."""

    OPEN = "open", "Unresolved"
    JUSTIFIED = "justified", "Justified override"


# --------------------------------------------------------------------------- #
# REP-03's field leg (W-REP-013, M-REP-008)
# --------------------------------------------------------------------------- #
REP03_PAYMENT_TOOL = "rep03_payment"

# Submission reason codes the device reads back through /sync/inbox `outcomes[]`.
REASON_PAYEES_NOT_ON_ATTENDANCE = "PAYEES_NOT_ON_ATTENDANCE"
REASON_CLAIMED_IN_PAYMENTS = "CLAIMED_IN_PAYMENTS"
REASON_FINALIZED_IN_PAYMENTS = "FINALIZED_IN_PAYMENTS"

# Why a payee could not be matched to an attendee. These reach the device as
# `errors[{code, path, message}]` on a rejected record and sit on the sheet's
# `validation.unmatched` for finance — one vocabulary, two audiences.
PAYEE_NOT_ON_ATTENDANCE = "PAYEE_NOT_ON_ATTENDANCE"
PAYEE_AMBIGUOUS_NAME = "PAYEE_AMBIGUOUS_NAME"
PAYEE_DUPLICATE_ATTENDEE = "PAYEE_DUPLICATE_ATTENDEE"
PAYEES_EXCEED_ATTENDEES = "PAYEES_EXCEED_ATTENDEES"
SESSION_ALREADY_PAID = "SESSION_ALREADY_PAID"

# Payload-shape refusals the JSON Schema cannot express on its own.
NO_PAYEES = "NO_PAYEES"
PAYEE_NAME_REQUIRED = "PAYEE_NAME_REQUIRED"
PAYEE_PHONE_INVALID = "PAYEE_PHONE_INVALID"
PAYEE_ACCOUNT_INVALID = "PAYEE_ACCOUNT_INVALID"
PAYEE_AMOUNT_INVALID = "PAYEE_AMOUNT_INVALID"


# --------------------------------------------------------------------------- #
# REP-03 path (c) — the photographed payment sheet (W-REP-014, M-REP-009)
# --------------------------------------------------------------------------- #
class PaymentExtractState(models.TextChoices):
    """A photographed payment sheet on its way to becoming a PaymentSheet.

    The same lifecycle MON-04's `AttendanceExtract` has, and for the same reason: the
    *model's* reading and the *committed* record must be separate things, so the diff
    between them survives and the accuracy question has an answer.

    `ready_for_review` is not "ready to commit". The commit is server-locked until the
    reviewer has been down every row — and on this sheet that lock is doing more work
    than on an attendance sheet, because the cells are bank details.
    """

    UPLOADED = "uploaded", "Uploaded"
    EXTRACTING = "extracting", "Extracting"
    READY_FOR_REVIEW = "ready_for_review", "Ready for review"
    COMMITTED = "committed", "Committed"
    REJECTED = "rejected", "Rejected"
    FAILED = "failed", "Extraction failed"


class PaymentExtractPageState(models.TextChoices):
    """One photographed page of a payment bundle (phase 41).

    MON-04's `ExtractPageState`, mirrored here because a module's enums are its public
    interface and reporting must not import monitoring's models to name a state.
    """

    UPLOADED = "uploaded", "Uploaded"
    EXTRACTING = "extracting", "Extracting"
    EXTRACTED = "extracted", "Read"
    FAILED = "failed", "Extraction failed"


class PaymentExtractFlagCode(models.TextChoices):
    """Why a cell or a sheet on a photographed payment sheet wants a second look.

    Most of these are **deterministic validators** — rules the model cannot satisfy by
    being confident. That distinction matters more here than anywhere else in the
    product: a transcription error on an attendance sheet is a wrong name a reviewer
    can catch later, and a transcription error on this sheet is money leaving for the
    wrong account. `LOW_CONFIDENCE` is the only advisory one, and phase 23 measured
    that the placeholder VLM reports 1.00 on cells it reads wrong — so on this sheet
    the arithmetic and the format rules are the defence, not the confidence.
    """

    ROW_COUNT_MISMATCH = "ROW_COUNT_MISMATCH", "Transcribed rows differ from the count written on the sheet"
    TOTAL_AMOUNT_MISMATCH = "TOTAL_AMOUNT_MISMATCH", "Transcribed amounts do not sum to the total written on the sheet"
    INVALID_NUBAN = "INVALID_NUBAN", "Not a 10-digit NUBAN account number"
    INVALID_NG_PHONE = "INVALID_NG_PHONE", "Not an 11-digit Nigerian phone number"
    INVALID_AMOUNT = "INVALID_AMOUNT", "Not a whole number of naira"
    MISSING_REQUIRED = "MISSING_REQUIRED", "Required cell is empty or was unreadable"
    DUPLICATE_IN_SHEET = "DUPLICATE_IN_SHEET", "Same name and account as another row on this sheet"
    NOT_ON_ATTENDANCE = "NOT_ON_ATTENDANCE", "This payee is not on the attendance for the activity"
    LOW_CONFIDENCE = "LOW_CONFIDENCE", "The model was unsure of these characters"
    # Phase 41. On a bundle of continuation sheets these two are worth more than every
    # confidence figure put together, and on the real Dambam form they are worth more
    # than the two totals above — that form prints **neither** total, so without the
    # serial numbers there is no arithmetic left to catch a page read short at all.
    PAGE_SEQUENCE_GAP = "PAGE_SEQUENCE_GAP", "The serial numbers do not run on from the previous page"
    ROW_SEQUENCE_GAP = "ROW_SEQUENCE_GAP", "The serial numbers skip or repeat within a page"


# The Tier-B extraction contract for REP-03. Keys are `PaymentRow` field names, so
# committing is a copy rather than a mapping — the semantics stay here in reporting
# and never reach the gateway (SAD §5.5).
PAYMENT_EXTRACT_COLUMNS: tuple[dict, ...] = (
    # `s_no` is not a payee field — it is the sheet's own serial number, read so the
    # bundle's completeness can be checked (phase 41) and dropped at commit.
    {"key": "s_no", "label": "S/No", "type": "number", "hint": "The serial number printed in the first column, as written."},
    {"key": "full_name", "label": "Name", "type": "text"},
    # The real eHA payment form carries Gender, and until phase 41 this contract did
    # not read it — so a sheet held for attendance that had not arrived was discarding
    # the GESI datum printed on the page.
    {"key": "sex", "label": "Gender", "type": "text", "hint": "Copy as written, e.g. M, F, Male, Female."},
    {"key": "designation", "label": "Designation", "type": "text"},
    {"key": "phone", "label": "Phone number", "type": "text", "hint": "Digits exactly as written. Never add or drop a digit."},
    {"key": "account_name", "label": "Account name", "type": "text"},
    {"key": "account_number", "label": "Account number", "type": "text", "hint": "Digits exactly as written. Never add, drop or reorder a digit."},
    {"key": "bank_name", "label": "Bank", "type": "text"},
    {"key": "amount", "label": "Amount paid", "type": "number", "hint": "Whole naira as written. Ignore any currency symbol or comma."},
    {"key": "signature_present", "label": "Signature", "type": "boolean", "hint": "True when the signature cell carries any mark."},
)

# Both totals a payment sheet usually prints at the foot of the page. Each is a
# **cross-check against arithmetic the model cannot fake**: the count catches a row
# read twice or missed, and the money total catches a digit read wrong in a way no
# format rule can — 4,500 read as 45,000 is a valid amount and a valid NUBAN row.
# Both are **optional**, and phase 41 is when that stopped being a technicality: the
# real Dambam form prints neither, on any of its sixteen pages. A bundle that carries no
# footer totals raises no total flags and is still committable — the serial-number
# sequence and the row-by-row human review are what stand behind it instead.
PAYMENT_EXTRACT_HEADER_FIELDS: tuple[dict, ...] = (
    {"key": "stated_total", "label": "Number of payees written on the sheet", "type": "number"},
    {"key": "stated_amount", "label": "Total naira written on the sheet", "type": "number"},
)

# Cells the reviewer must end up with a value in. Shorter than it might be: a sheet
# filled at a venue routinely lacks a bank name or a phone, and finance completes
# those. A row with no name and no amount is not a payment.
PAYMENT_EXTRACT_REQUIRED: tuple[str, ...] = ("full_name", "amount")

# How far the transcribed amounts may sum from the total printed on the page before it
# is flagged, in naira. Zero: this is arithmetic, and "close" is not a thing money is.
PAYMENT_TOTAL_TOLERANCE = 0


class IndicatorStatus(models.TextChoices):
    """How completely the platform captures a CoMM-R framework indicator (phase 58)."""

    AVAILABLE = "available", "Available"
    PARTIAL = "partial", "Partial"
    GAP = "gap", "Not captured yet"


class Aggregation(models.TextChoices):
    """How an indicator's facts combine within a period (`reporting.indicators`)."""

    SUM = "sum", "Sum"
    DISTINCT = "distinct", "Distinct communities"


class ReportingFact(models.TextChoices):
    """Approved facts reporting contributes to the CoMM-R indicator framework itself."""

    ACTIVITY_REPORT = "activity_report", "Activity report approved (REP-05)"
    INDIVIDUAL_PAID = "individual_paid", "Individual paid, by sex (REP-03)"
