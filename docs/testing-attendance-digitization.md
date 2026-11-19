# Testing MON-04 attendance capture by hand

How to exercise all three attendance capture paths (W-MON-04-010) on a local instance,
including the AI Tier-B paper path (SAD §13, P-ADR-007). Written for a reviewer poking at
the product, not for CI — the automated suite is `modules/monitoring/tests/`.

Everything below is under **Community hub → Monitoring → Attendance (MON-04)**.

## 0. What each path needs

| Path | Requirement |
|------|-------------|
| (a) Web direct entry | nothing — always available |
| (b) Mobile venue capture | the Flutter app, or a `POST /api/v1/sync/batch` with a `mon04_attendance` tool payload |
| (c) **Paper digitization** | `AI_TIER=b` + an `AI_VISION_MODEL` tag, and the sidecar running with that model pulled |

Path (c) is the only one with a hardware/config prerequisite. With `AI_TIER=none` or `a`,
the "Digitize photographed sheet" action does not render and everything else is unchanged
— that degradation is itself worth checking (W-MON04-110).

## 1. Web direct entry (path a)

1. **New session** → fill activity title/location/dates.
2. Add two attendees with the **same name and phone** → save.
3. Open the session: the second row carries a `possible duplicate` badge (W-MON-04-030).
4. The session appears in the MOV evidence picker (Reports → any report → evidence) and,
   with `manage_payments`, under **Payment Sheets → new sheet from session** (FR-W-071).

## 2. Paper digitization (path c)

### Enable the tier

```bash
# envs/.env
AI_TIER=b
AI_VISION_MODEL=qwen2.5vl:7b     # placeholder — audit the licence first (P-ADR-009)

make docker-ai                    # starts the ollama sidecar and pulls the model(s)
docker compose -f docker-compose.dev.yml up -d web worker   # pick up the new env
```

Check what the instance now advertises:

```bash
curl -s localhost:8000/api/v1/ai/capabilities -H "Authorization: Bearer $TOKEN" | jq .data
# → {"tier":"b","vision":true,"vision_model_tag":"qwen2.5vl:7b","vision_reachable":true,…}
```

`vision: true` is what puts the button on screen. `vision_reachable: false` means the tag
has not been pulled yet — the action still renders and the upload sheet warns you, because
an operator who provisioned the RAM deserves "the model is not answering" rather than a
silently missing feature.

### Walk a sheet through

1. **Digitize photographed sheet** → activity details + the photos of a sheet → *Digitize*.
   Pick **several** pages, in order: a register runs to continuation sheets, so the
   uploader takes a page list and one bundle becomes one session (phase 41). The demo
   seed makes one single-page sheet and one three-page bundle for exactly this.
2. The sheet appears under **Photographed sheets** as `reading…`, then `needs review`.
   Transcription is a Celery job on the local model: minutes on CPU, seconds on a GPU.
3. The review screen is the point of the feature. Check, in order:
   - the photo loads on the left and **zooms** (validators are useless if you cannot read
     the page);
   - on a bundle, the **page rail** above the image steps through the pages and shows how
     many rows came off each. Click a row in the grid: the rail must jump to *that row's*
     page — checking row 25 against page 1 is the failure the rail exists to prevent;
   - the grid stays **one continuous list** with a page divider, and the row numbers run
     across the bundle rather than restarting at 1 on every page;
   - **flagged cells** are outlined and explained under the row — row count vs the total
     written on the sheet, any phone that is not 11 NG digits, in-session duplicates,
     empty required cells, and low-confidence highlights;
   - **Commit is disabled** and the footer says how much is left to check;
   - ticking a row's **vs photo** box counts it as reviewed; editing a cell counts too;
   - the commit only unlocks when **every row and every flag** has been visited. This is
     the whole safety argument: the prototype's misread name scored 0.88 confidence and
     carries no flag at all, so nothing but a human going down the page catches it.
4. **Commit** → an ordinary `AttendanceSession` labelled `Paper sheet`. Open it: the rows
   are indistinguishable from typed capture (sex mapped to option codes, duplicates
   flagged by the same MON-04 assist), and it feeds GESI facts, MOV evidence and payment
   prefill like any other session.
5. Try the other exit too: **Reject photo** with a reason → no session is created, and the
   sheet stays in the list marked `Rejected` with the reason, which is how the person who
   photographed it learns to take another one.

### Things worth trying to break on a bundle

- **Re-photograph one page** of the three. Only that page's rows should vanish; your
  corrections and ticks on the other two must survive, and the commit re-locks because a
  page is unread again. This is the guarantee the whole page model exists for.
- **Remove a page** and watch the pages after it renumber, so the bundle stays 1..n.
- **Add a page** to a bundle you are part-way through reviewing, then *Digitize* again:
  the new page reads while the rows you already checked stay editable and still ticked.
- Try to **remove the only page** of a single-page sheet — refused, with rejection named
  as the operation that means "this is not usable".
- If your sheet numbers its rows, **skip a page** on purpose. The serial numbers should
  say a page is missing, and putting two pages in the wrong order should say one may have
  been photographed twice. On a form with no printed totals this is the only completeness
  check there is.

### Things worth trying to break

- Delete a row the model invented, and **Add a row the model missed** — the row-count flag
  should follow what is actually on the grid.
- Correct a flagged cell, then look at the message: it strikes through with "edited,
  re-checked when you save" rather than claiming a filled box is empty.
- Hit the commit endpoint directly while the review is unfinished:
  `POST /api/v1/attendance-extracts/{id}/commit` → **409 `REVIEW_INCOMPLETE`**, listing
  what is unvisited. The disabled button is a courtesy; this is the control (W-SYS-002).
- Turn `AI_TIER` back to `a` and reload: the action disappears, but a sheet already
  transcribed stays reviewable and committable — disabling the tier must not strand work a
  human has already done.
- Check the audit log (Settings → Audit Log) for the committed extract: source image,
  model tag, prompt version, reviewer, and the field-level diff between what the model
  read and what was committed.

## 3. Seeding a sheet without a GPU

To exercise the review screen without pulling a 6 GB model:

```bash
.venv/bin/python manage.py shell < scripts/seed_attendance_extract_demo.py
# …and when you are done with it:
SEED_CLEAN=1 .venv/bin/python manage.py shell < scripts/seed_attendance_extract_demo.py
```

It prints a community URL and creates two sheets in `needs review`, so you can commit one
and reject the other. Only the vision model is stubbed — with the pinned response the test
suite uses (`modules/monitoring/tests/golden/attendance_extraction/simulated_extraction.json`)
— so the upload, the preprocessing, the validators and the rows are all real. The script
makes its own project, community and user, and `SEED_CLEAN=1` removes all of it including
the bucket objects. **Development only**: it fabricates a transcription, which is the one
thing the real pipeline must never do.

Each seeded sheet carries one of every flag type: a stated total that disagrees with the row
count, a 10-digit phone (correctly transcribed — the *page* is wrong), a duplicate row, an
illegible name returned as null, and two low-confidence cells. One thing it deliberately
does **not** flag is row 2's `Ibrahin Musa`, a misread at 0.88 confidence: that one is only
catchable by eye, which is why the commit lock is a full-sheet review.

## 4. If the transcription fails

Two failures dominate, and both are configuration rather than the model:

- **"The answer was cut off after N tokens…"** — the context window has to hold the image,
  the prompt *and* the answer. Measured on `qwen2.5vl:7b` against a 1240×1754 sheet: 3411
  tokens before a cell is written, ~245 per row. Raise `AI_EXTRACT_CONTEXT_TOKENS` (default
  12288 ≈ 36 rows); it costs RAM for the KV cache. Every run records what it used on the
  `AIDraftJob` row (`notes.usage`), so size it from that rather than guessing.
- **"The vision model is not answering"** on the upload sheet — `AI_TIER=b` with the tag not
  pulled, or the sidecar down. `docker exec <ollama> ollama list` to check, `make docker-ai`
  to pull. Note the runtime floor: the VLM will not pull on Ollama 0.6.x.

Expect ~2 minutes per sheet warm on CPU (5 minutes cold), and remember what the model's
confidence is worth: `qwen2.5vl:7b` reports 1.00 on every cell including ones it misread,
which is exactly why the commit is locked on a human reading every row.

## 5. If the photo does not load

The review screen is worthless without the image, and there are two ways to misconfigure
it — both about the fact that media lives on MinIO, a different origin from the app
(P-ADR-008):

- `MINIO_PUBLIC_ENDPOINT` — the address the **browser** reaches MinIO at. Signed URLs are
  signed for a specific host (SigV4 covers `Host`), so this must be set whenever it differs
  from `MINIO_ENDPOINT`, which is how the *API process* reaches storage. The docker dev
  stack sets it to `localhost:9000`.
- `CSP_MEDIA_ORIGINS` — the same origin(s), for the Content-Security-Policy. Defaults to
  `MINIO_PUBLIC_ENDPOINT`; set it explicitly to list several.

Symptom of getting either wrong: a broken-image icon and nothing in the server log, since
the request never reaches Django.
