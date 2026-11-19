# Phase 41 — A paper sheet is a bundle of pages, not a page

## Status: ☑ done

## Goal
Asked for (2026-09-10), with the evidence attached: *"this tells me that the payment
sheet and attendance to be uploaded by a user might [be] multiple pages for an activity
how do we adjust to capture this"* — along
`1.1.9 Dambam WDC Deployment payment Form.pdf`, a real signed sheet from Bauchi.

That bundle is **160 payees across 16 continuation sheets** for one activity
(`1.1.9 Deployment of WDC`, Dambam, 17–18/10/2025). Ten rows to a page, the header
re-copied by hand on every one of them, `S/No` running unbroken 1 → 160.

Phase 40 recorded "one photograph per sheet" under *Left deliberately*, and phase 39
made the same call for attendance. The Dambam bundle is the counter-evidence, and it
does not merely make the record read oddly — **it hard-blocks the paper route**:

* 16 photographs become 16 `PaymentExtract` rows, then 16 `PaymentSheet` rows for one
  disbursement;
* `PaymentExtractService._open_sessions` excludes any session another sheet has already
  claimed, and the activity has **one** attendance session. The first page's sheet
  takes it and matches; the other fifteen find nothing free and are held in
  `awaiting_attendance` for ever.
* So 150 of the 160 people on that paper can never be paid through the route built to
  pay them.

The attendance mirror fails more quietly and just as wrongly: 16 `AttendanceSession`
rows for one two-day deployment, so REP-05 reports `session_count: 16`, prints sixteen
MOV rosters of ten, and `dedup_key` — which is scoped to a session — never once looks
across a page break.

So the unit becomes the **bundle**. One extract holds many pages; one commit produces
one `PaymentSheet` or one `AttendanceSession`.

**Two decisions were the user's and were asked before building:**

1. **Pages live under one extract**, as a child table — not a bundle row grouping many
   single-page extracts, and not a sheet that later commits append onto. The extract
   already means "one sheet on its way to becoming a record", and a 16-page register
   *is* one sheet; every commit-time control (the review gate, the attendance matcher,
   the commit diff) then keeps working at exactly the altitude it was written for.
2. **Both paper paths, and the column contract with them.** MON-04 has the same defect
   and is the same code shape, and the real form carries two columns our contract does
   not.

## What the real form taught us
Four findings from the Dambam bundle, each of which changes something:

| Finding | Consequence |
|---|---|
| The header is **re-copied identically on every page** | The uploader-supplied header stays per-bundle. The model is never asked for it, on any page. |
| `S/No` runs **continuously 1 → 160** across the bundle | A completeness check exists that no per-page total can give: a gap or a repeat in the sequence *is* a missing or duplicated page. Hence `s_no` joins both column contracts and `PAGE_SEQUENCE_GAP` / `ROW_SEQUENCE_GAP` join the validators. |
| The handwritten page numbers are **unreliable** — PDF page 16 is marked "9" | Bundle order comes from `page_number` as uploaded, and row order from `(page_number, index)`. What the paper says in its corner is not read and not trusted. |
| There are **no footer totals at all** — no count, no naira sum | Phase 40's central defence (*"the two totals are the point"*) is **absent on this form**. `stated_total` / `stated_amount` stay optional and stay valuable when present; on a bundle without them the S/No sequence and the row-by-row human review are what stand between a misread digit and a payment. This is the phase's uncomfortable finding and it is written down rather than smoothed over. |
| The form carries a **Gender** column; `PAYMENT_EXTRACT_COLUMNS` does not | A held sheet whose attendance has not arrived is currently discarding the GESI datum printed on the page. `sex` joins the payment contract and `PaymentRow`. |

## Requirement IDs
**W-REP-014** and **W-MON04-100** amended (a photographed sheet is a page bundle);
**W-MON-04-030** extended (the duplicate assist spans the bundle, not the page);
**M-REP-009** / **M-MON04-030** amended (a handset parks a bundle and may append to it
after the fact); sync contract **§7.7** and **§7.14** amended; ADD-REP v1.7.

## Depends on
Phases 23 (the Tier-B pipeline), 39 (the activity anchor and the attendance-matching
control), 40 (the payment paper leg this generalises).

## Tasks

### Backend — the page becomes a row
- [x] `monitoring.models.AttendanceExtractPage` — `extract` FK, `page_number`,
      `source_image_id`, per-page `state`/`job_id`/`model_tag`/`prompt_version`/
      `preprocessing`/`error`, `unique_together (extract, page_number)`
- [x] `reporting.models.PaymentExtractPage` — the mirror
- [x] Migrations, each carrying a **data migration** that lifts every existing
      extract's `source_image_id` into its page 1, then drops the column. No
      photograph parked before this phase loses its extract.
- [x] `monitoring.enums`: `ExtractPageState`, `ExtractFlagCode.PAGE_SEQUENCE_GAP` and
      `ROW_SEQUENCE_GAP`, `s_no` in `ATTENDANCE_EXTRACT_COLUMNS`
- [x] `reporting.enums`: `PaymentExtractPageState`, the two new flag codes, `s_no` and
      `sex` in `PAYMENT_EXTRACT_COLUMNS`
- [x] `PaymentRow.sex` + migration; carried into the sheet at commit, and into REP-03's
      serializer and register export

### Backend — services
- [x] `park` / `request` accept `source_images` (a list) **and** keep `source_image`
      working, so a handset that has not shipped yet is never broken
- [x] `add_page` / `replace_page_image` / `remove_page`: append page 17, re-photograph
      page 7 in place keeping the other fifteen transcriptions, drop a page shot twice
- [x] `digitize` fans out **one vision job per page** — a 16-page bundle is sixteen
      small strict-JSON reads, not one impossible one — and the extract reaches
      `ready_for_review` only when every page has landed or failed
- [x] `_collect` merges each page's rows in `(page_number, index)` order and stamps
      `page` + `page_row_index` onto every row
- [x] Row ids stay stable across a re-collect, so a reviewer's visits on pages 1–6
      survive page 7 being re-read
- [x] `extracts.py` / `payment_extracts.py`: `PAGE_SEQUENCE_GAP` (a page with no rows,
      or a page whose `s_no` block does not abut its neighbour's) and `ROW_SEQUENCE_GAP`
      (a gap or repeat inside a page); the duplicate assist now spans the bundle
- [x] Commit is unchanged in shape and produces **one** record from every page's rows

### Backend — endpoints
- [x] `POST /attendance-extracts/{id}/pages`, `PATCH|DELETE …/pages/{page_id}`
- [x] `POST /payment-extracts/{id}/pages`, `PATCH|DELETE …/pages/{page_id}`
- [x] `POST /payment-sheets` and `POST /attendance-sheets` accept `source_images[]`
- [x] Page mutation is refused once the extract is `committed` or `rejected`

### Web
- [x] `AttendanceExtractReview` / `PaymentExtractReview`: a page rail beside the image,
      the grid staying one continuous list with a page divider and the running S/No
- [x] Clicking a flagged row scrolls the rail to **that row's page** — a reviewer
      checking row 137 must be looking at page 14
- [x] Add / replace / remove a page from the review screen, with the per-page state
      (unread · reading · read · failed) visible
- [x] The queue lists a bundle as one entry with its page count

### Mobile (separate repo — landed there as its phase 22)
- [x] `SheetCaptureScreen` captures and reorders a **page list** before parking; the
      button counts pages and "Start a new sheet" keeps two registers apart
- [x] Offline: pages upload independently (steps 1–3 per page) and the bundle is handed
      in when all have confirmed (step 4 per bundle); a page that fails is retried
      without re-shooting the rest, and one that has **exhausted** its retries no longer
      strands the pages beside it
- [x] Append a page to a bundle already handed in — which needed the server's `add_page`
      widened to the **parking device** while the bundle is still `uploaded` (see the
      log below)
- [x] `flutter test` 878 → 892 (8 uploader/queue + 6 capture screen), `flutter analyze`
      clean, ARB parity (7 keys × 2)

### Docs & gates
- [x] This file, overview row 41, contract §7.7 + §7.14, ADD-REP v1.7, SRD-M, FRD-M,
      `docs/user-guide.md` + `.html`
- [x] `make test` (1630 → **1664**), `make lint`, `make lint-imports` (17 kept),
      `make openapi`, `make fe-test` (158 → **165**), `make coverage`

## Acceptance
- [x] A 16-page bundle of the Dambam form parks as **one** extract, digitizes as
      sixteen jobs, reviews as one 160-row grid and commits to **one** `PaymentSheet`
      with 160 rows, matched **once** against the activity's attendance
- [x] The same bundle on the attendance path commits to **one** `AttendanceSession`, so
      REP-05 reports one session and prints one roster
- [x] A duplicate payee on page 3 and page 11 raises the duplicate flag — the check the
      per-page model could not perform
- [x] Removing page 7 from a 16-page bundle raises `PAGE_SEQUENCE_GAP` (S/No jumps
      60 → 71) and the commit is locked until a reviewer visits it
- [x] Re-photographing page 7 keeps every visit and edit on the other fifteen pages
- [x] A bundle whose form prints **no** totals raises no count or naira flag, and is
      still committable — the Dambam case must not be blocked by a missing footer
- [x] An extract parked before this phase still opens, with its one photograph as
      page 1
- [x] A handset still on the single-`source_image` payload parks successfully
- [x] Page mutation on a committed extract is refused
- [x] No audit row quotes an account number or a phone number, on any page

## Notes / decisions log

### The bug was not cosmetic, and that is worth stating precisely
The obvious reading of "sixteen extracts for one sheet" is that the record looks wrong.
It was worse than that. `PaymentExtractService._open_sessions` excludes any attendance
session another sheet has already claimed — a deliberate financial control from phase
39, so one session cannot be paid twice — and an activity has **one** session. So the
first page's sheet claimed it and matched; pages 2–16 found nothing free and were held
in `awaiting_attendance` permanently, with no operation that could ever release them.

150 of the Dambam bundle's 160 payees could not be paid by the route built to pay them,
and nothing in the UI would have said why. `test_a_multi_page_bundle_becomes_one_sheet_matched_once_against_the_attendance`
is the regression test for exactly that, and
`test_the_payment_service_still_refuses_a_second_sheet_for_the_same_session` pins that
the control itself was not weakened to fix it — two *separate* bundles for one activity
still reach one draft and one held sheet. The refusal was never the bug; applying it to
page 2 of one sheet was.

### The real form demolished phase 40's central claim, and the fix is not a bigger claim
Phase 40's decisions log says, in its own heading, **"the two totals are the point, not
the confidence"**: a payment sheet prints a payee count and a naira total, and those are
arithmetic the model cannot fake. It is a good argument and it was the right one to
build on.

The Dambam form prints **neither**. Not on page one, not on page sixteen. So on the
commonest real eHA payment sheet, every arithmetic defence phase 40 rests on is simply
absent, and what was left was confidence — which phase 23 measured at 1.00 on cells the
model read wrong.

What that form *does* print is `S/No`, running unbroken 1 → 160 across sixteen sheets,
and continuation-sheet serials are arithmetic the model cannot fake either. Hence
`PAGE_SEQUENCE_GAP` and `ROW_SEQUENCE_GAP`. It is a weaker check than a money total — it
catches a page or a row that went astray, never a digit read wrong inside a present row
— and it is stated that way in the code rather than dressed up. On a bundle with no
totals, the row-by-row human review is doing more of the work than anybody would like,
and the honest response to that is to say so where the next person will read it.

Both header totals stay **optional** and stay valuable when a form prints them.

### Pages under one extract, not a bundle above many extracts
The user's call, asked before building, and the alternative was real: keep one extract
per photograph and add a grouping row. It would have been less schema churn and per-page
reject would have been free.

It was refused because every commit-time control — the review gate, the attendance
matcher, the commit diff, `committed_sheet` — is written at the altitude of "one extract
becomes one record". Lifting all of that to a bundle row would have left single-page
extracts as a second code path forever, and the controls are the part of this feature
that must not have two implementations. The cost of the choice is that per-page repair
had to be built deliberately (`replace_page_image` dropping only that page's rows), and
`test_re_photographing_one_page_keeps_the_other_pages_work` is what holds it.

### The paper's own page numbers are not read
PDF page 16 of the Dambam bundle is marked "9" in the corner. The handwritten numbers do
not survive scanning, re-collation or a sheet handed in out of order, so `page_number` is
the **bundle's** order — the order the pages were uploaded in — and the corner is neither
read nor trusted. What carries continuity across pages is the `S/No` column, which is
printed with the rows it belongs to and cannot drift from them.

### One vision job per page, and the reason is not the token budget
It reads as an optimization and it is not. A model asked for 160 rows in one strict-JSON
response is being handed the request most likely to come back truncated halfway down —
in the one feature where a silently short answer means people do not get paid. Per page,
a truncated answer is *one page that failed*, visibly, with the other fifteen still
reviewable and that page re-readable on its own.

### A bundle under review can still be reading a page
Found by a test. `test_pages_can_be_added_to_a_bundle_already_handed_in` failed on
`digitize` refusing anything that was not `uploaded`, which made "add page 16" an action
with no way to finish. The obvious fix — let `digitize` run on a `ready_for_review`
bundle — then put the whole bundle into `extracting`, which locks `save_review` and
throws a reviewer out of the fifteen pages they were part-way through.

So the state model gained a real case rather than a workaround: **a bundle that already
holds rows stays `ready_for_review` while a late page reads.** The page carries
`extracting`, the bundle does not, `_collect` was widened to poll a reviewable bundle,
and the list view polls a bundle whose *page* is out even when the bundle reads as
finished. `test_a_page_added_to_a_bundle_under_review_can_still_be_read` asserts that
page 1's visits survive page 2 landing.

### Two defects fixed on the way past, both in this blast radius
**The attendance review serializer could wipe the grid.** Phase 40 found and fixed
`rows = ListField(required=False, default=list)` on the *payment* serializer — an
omitted `rows` arrives as `[]`, which the service cannot tell from "delete every row",
so a client correcting only the stated total deletes the transcription.
`AttendanceExtractReviewSerializer` still had it. On a single sheet that was one page
lost; on a sixteen-page bundle it is 160 transcribed rows, so it was fixed here rather
than noted.

**The payment column contract was not reading the form's Gender column.** `PaymentRow`
had no `sex`, so a sheet held for attendance that had not arrived was discarding the one
GESI datum printed on the page — and a held paper sheet is precisely the record with
nowhere else to get it from. `sex` joins the contract, the row, the API and the XLSX
register (as `M`/`F`, as the paper writes it), normalized at commit by a mirror of
`monitoring._normalized_sex`.

### The duplicate check that could not previously exist
`AttendanceRow.dedup_key` is scoped to a session and `account_key` to a sheet, so with
one extract per photograph the same person on sheet 3 and sheet 11 lived in two records
that nothing compared. It was not a check that was missing; it was a check that was
structurally impossible. Continuation sheets are exactly what make signing twice easy,
so this is one of the phase's more valuable side effects rather than a nicety.

### Renumbering is two passes, and Postgres made that decision
`unique_together (extract, page_number)` means shifting page 8 → 7 while 7 still exists
trips the constraint. `remove_page` therefore parks the following pages at `10_000 + n`
and then brings them down. Ugly, deliberate, commented at the site.

### Compatibility is a requirement, not a courtesy
`source_image` (singular) is still accepted on both park endpoints, indefinitely. The
shipped Flutter app sends it, and a server that started requiring `source_images` would
have stopped every field officer's app from handing in sheets the day it deployed. Both
image fields are declared optional on the serializer and the *service* requires one of
them — the one place that can explain itself in a sentence. Two tests pin it, one per
module.

### The migrations were hand-ordered
`makemigrations` offered to drop `source_image_id` **before** creating the page table,
which would have discarded every photograph parked before this phase. Both migrations
create, lift each extract's image into its page 1, then drop the column; the reverse
returns page 1's image and is lossy by nature, which is correct — pre-41 code can only
render one image anyway.

### Two things the bundle broke quietly, both caught by reading the code again
**`page_count` was an N+1 on the queue.** Both list endpoints are unbounded, and a
`COUNT` per row is fifty queries for a queue of fifty bundles. The list queryset now
annotates `_page_count` and `_serialize` prefers it, falling back to the relation for a
detail read.

**Neither review screen would have polled for a late page.** Both poll on the
*extract's* state, and the whole point of the fix above is that a bundle gaining a page
stays `ready_for_review` — so the new rows would have landed on the server and the
screen would have sat there until somebody reloaded. `extractIsSettling()` in each
module's `api.ts` is the predicate now: the bundle's state **or** any page still
`extracting`. Deliberately not "any page not `extracted`" — a page at `uploaded` is a
parked bundle waiting to be typed, and that would poll for ever.

### Verified against real data, not only a fresh schema
The test suite builds its schema from scratch, so no test exercises the data migration
with rows already in the table — and that migration is the one thing standing between
this phase and every photograph parked before it. So it was run against the dev
database's 12 existing extracts and the before/after compared row by row: all 12 kept
their exact `source_image_id` as page 1, and the page state mapped as intended
(`failed → failed`, `ready_for_review → extracted`, `uploaded → uploaded`). That is the
evidence behind the "an extract parked before this phase still opens" acceptance box.

### The mobile leg forced a permission back open, and that is the phase's best finding
`add_page` shipped gated on the reviewer's permission — `MANAGE_MONITORING` or
`MANAGE_PAYMENTS`. Correct for the web, and it made the offline ending **impossible**,
which only became visible when the handset side was written against it.

`park` deliberately needs neither permission: the person holding sixteen sheets of paper
is the officer who collected them, and MON-04 has said since phase 17 that requiring the
reviewer's permission there would mean the evidence could only be handed in by somebody
who was not present. Requiring it to *finish* the same bundle is the same mistake wearing
a different hat — a handset that got fifteen pages up before the signal went could never
hand in the sixteenth.

So `add_page` now has two callers: a reviewer with the permission, at any point before
the bundle settles; and **the device that parked it**, while the bundle is still
`uploaded`. The window closes the moment a reviewer starts, because a page arriving under
somebody mid-review changes what they are checking. Ownership is checked, not merely
authentication — `test_a_device_cannot_add_pages_to_somebody_elses_bundle` pins that —
and the mobile side treats the resulting `FORBIDDEN` as permanent, so a page whose window
has shut is surfaced to the worker with a reason rather than retried against a door that
is closed.

### Left deliberately
**Nothing on the mobile side.** It landed as phase 22 in
`~/Desktop/projects/xchangebox/smart_commr` — see that repo's BUILD_PLAN. The server
accepts both the singular and the list payload, so the two repos remain independently
deployable in either order.

**No golden fixture for a bundle.** The two new test files author their pages inline via
a local `PagedVisionClient`, because what is under test is merging, ordering and the
sequence rules — not a pinned model response. The single-sheet golden corpus is
untouched, and `simulated_extraction.json` carries no `s_no`, which is why the existing
suite sees no sequence flags: that fixture is a form with no serial column, and silence
is the documented behaviour.

**`AttendanceSheetQueue` / `AttendanceSheetUploader` still understate what they do** —
phase 40 noted this and it is still true; the new `SheetPageRail` is at least named for
both kinds of sheet.

**The page rail lists page numbers, not thumbnails.** Sixteen signed image URLs rendered
at once is sixteen downloads for a strip nobody reads as pictures; what a reviewer
navigates by is the page number and the row count.
