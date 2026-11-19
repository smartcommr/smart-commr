# Phase 43 — Both signed sheets as Excel, in eHA's own template

## Status: ☑ done

## Goal
Asked for (2026-09-16): *"add export capabilty to the extracted attendance sheet and
payment sheet as excel"*, with eHA's `Payment template` spreadsheet supplied as the
layout to follow.

Four artifacts, and only one of them existed. An activity leaves two pieces of signed
paper, and each exists in two states worth exporting:

|  | committed record | transcription under review |
|---|---|---|
| **Attendance** | ☐ → **new** | ☐ → **new** |
| **Payment** | ☑ existed (`payment_render`) | ☐ → **new** |

The register had no Excel export at all — the commonest sheet in the product, and the
one an M&E officer is most often asked to circulate.

## Requirement IDs
**W-REP-016** and **W-REP-016.1** (new, ADD-REP v1.9). Touches W-REP-006 (the
financial-PII audit class), W-SYS-002 (a register is a PII read), FR-W-071 (an excluded
payee keeps their reason), W-REP-014 v1.7 (the `sex` column, and untrustworthy
handwritten page numbers), SAD §7.5 (the review gate).

## Tasks
- [x] `reporting/sheet_render.py` — one column-spec-driven builder in the template's
      geometry, and the four sheet specs over it. `payment_render.py` deleted, its
      workbook folded in.
- [x] `ExportService.render_attendance_session` / `.render_attendance_extract` /
      `.render_payment_extract`, plus `_workbook()` factoring the shared
      try/except-to-`SERVICE_UNAVAILABLE` the four exports now share.
- [x] Four routes: `/attendance-sessions/<id>/export`,
      `/attendance-extracts/<id>/export`, `/payment-extracts/<id>/export`, and the
      existing `/payments/<id>/export`.
- [x] Export buttons on all four surfaces, through `downloadBinary`.
- [x] `modules/reporting/tests/test_sheet_exports.py` — the template's geometry, the
      draft warning, the two added columns, the finance gate, the audit rows.

## Acceptance
- [x] A committed register and a committed payment sheet both export, matching the
      supplied template's geometry cell for cell.
- [x] Both transcriptions export, warned as uncommitted, each row carrying its page.
- [x] `make test`, `make lint`, `make lint-imports` pass.

## Notes / decisions log

### One builder, because four openpyxl functions would become four products
The obvious shape was a renderer per sheet, and it was refused. The four exports differ
in their **columns** and in nothing else that matters: same gutter, same title cell,
same header box, same grid, same freeze pane. Written four times, a border added to one
of them in a hurry becomes a difference nobody notices until a finance officer has two
files open side by side. So the layout is declared as a `Column` spec and the styling
lives in one function; a new sheet type is a spec, not a renderer.

The immediate proof it was right: folding the existing payment workbook onto the shared
builder — a full layout change, from the old bank-advice shape to eHA's template —
broke none of `test_payments.py`, because those tests assert *values*, and the values
were the part that did not move.

### Two columns the template does not print, and no more
The template prints nine: SN, Full Name, Designation, Phone Number, Account Name,
Account Number, Bank Name, Amount, Signature. Following it exactly would have cost two
things the product is required to keep:

* **Gender.** Phase 41 added `sex` to `PAYMENT_EXTRACT_COLUMNS` for one reason: the real
  Dambam form prints it, and a sheet held for attendance that had not arrived was
  otherwise discarding the only GESI datum on the page. Dropping the column at the
  export would re-open that hole at the last step.
* **Status.** FR-W-071's alternate flow requires an excluded attendee stay in the table
  **with their reason** — the sheet must remain a complete account of the session. With
  no Status column an excluded payee reads as someone who was never on the paper, which
  is the opposite of what happened.

Both are appended rather than interleaved, so the template's own nine still read
left-to-right in its own order for anyone reconciling the two files.

`Acivity Title`'s misspelling is eHA's and is reproduced. Correcting it silently would
make our export stop matching the file it is meant to be checked against, which is a
worse outcome than a typo.

### Data rows are not bold, and that is the only styling deviation
Every cell in the blank template is Arial bold 16 — fill-in-by-hand styling, not a
decision about 160 rows of data. Headers keep it; data rows are Arial 12.

### Letting an unreviewed transcription out, deliberately
The review gate keeps extract data out of dashboards, prefill and reports, and the first
instinct was to keep it out of exports too. That is the wrong call for one specific
reason: **the export is the review**. A sixteen-page bundle checked against sixteen
photographs is spreadsheet work, and a reviewer denied the file does not review more
carefully — they retype 160 rows into their own spreadsheet, unflagged, untraceable, and
now diverged from ours.

So it goes out, with the three conditions W-REP-016.1 names: a **DRAFT TRANSCRIPTION —
NOT COMMITTED** warning above the grid and again beneath it, the **page** and open
**flags** on every row so a value can be traced to the photograph that produced it, and
`manage_payments` on the payment one. A spreadsheet outlives the screen it came from;
nothing else in the file would say the numbers were never checked.

### The transcribed total is summed from the cells, not read from the header
A payment sheet's printed naira total is the cross-check W-REP-014 leans on, and the
whole value of the check is that the printed total and the transcribed rows are allowed
to disagree. An export that printed the header's figure would be showing the reviewer
the number they are trying to test *instead of* the one under test.

### A latent bug the attendance export found
`build_workbook`'s totals row merges the label across everything to the left of the
figure's column. Given a total on the **first** column there is no "left", so the label
and the value were written into the same cell and one silently won. It surfaced the
first time a caller totalled `SN`; the builder now spans right instead. The attendance
register then dropped its totals row anyway — a register's total is a row count, and the
header box already gives it with the GESI split a reader actually wants — but the
builder is correct for the next caller.
