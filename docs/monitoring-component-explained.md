# The Monitoring Component — Plain-English Guide

> How the five Monitoring tools (MON-01…05) fit into the SMART CoMM-R picture,
> where each one gets its data, and why the implementation looks the way it does.
> Written to be read alongside the source workbook
> (`smart comm r Monitoring Component.xlsx`) and `docs/srd/srd_web.md` §3B.
>
> Implementation: `modules/monitoring/` (models, `services.py`, `rows.py`);
> the mobile contract extensions are in `docs/sync-contract-v1.md` §7.

---

## TL;DR — where Monitoring sits

CoMM-R runs across four DACR phases: **Entry → Planning → Implementation → Transition.**
The three components map onto that timeline:

- **Mobilization** (Entry/Planning) — *decide what to do*: map communities, assess
  needs, and write the plans (Action Plan **MOB-08**, Transition Road Map **MOB-18**, etc.).
- **Monitoring** (Implementation) — *track whether it's actually happening*: this component.
- **Reporting** — *tell the story with the numbers*: narrative reports built from
  Monitoring data (phases 19+).

So Monitoring is the **execution-tracking layer in the middle**. It doesn't invent
new plans; it takes the plans Mobilization produced and follows them through
delivery — recording status, supervision findings, who attended, and how
dissemination went. Reporting then reads Monitoring to write reports.

```
MOB-08 Action Plan  ─seed→  MON-01 Implementation Tracker ─┐
MOB-18 Transition Roadmap ─seed→ MON-03 Transition Tracker ┤
                              MON-02 Supervision Visits ────┼─→ Reporting facts
                              MON-04 Attendance ────────────┤   (weekly / monthly /
                              MON-05 Dissemination ──────────┘    activity reports)
```

---

## The five tools

| Tool | What it is | Seeds from | Web / Mobile | Shape |
|------|-----------|-----------|--------------|-------|
| **MON-01** Implementation Plan Tracker | "Are we doing the activities we planned, and where are they up to?" | **MOB-08 Action Plan** (see below) | Web grid **+ mobile** row updates | **Living tracker** — rows editable forever |
| **MON-02** Monitoring & Supervision Checklist | A supervisor's field-visit assessment against **13 fixed focus areas** (Done / Not done / N-A) | — (captured fresh) | Web form **+ mobile** capture | **One-shot** record + a reviewed-by sign-off |
| **MON-03** Program Transition Tracker | "Are we executing the handover roadmap?" | **MOB-18 Transition Road Map** | Web grid + mobile row updates | **Living tracker** (same engine as MON-01) |
| **MON-04** Attendance Template | Who attended an activity (feeds participant / GESI counts and payments in Reporting) | — (captured fresh) | Web entry **+ mobile** capture; paper photo → AI later | Relational session + attendee rows |
| **MON-05** Program Dissemination Checklist | Tracking dissemination of results | — (captured fresh) | Web only | **Living checklist** — the display view *is* the editor |

### "Living tracker" vs "one-shot"
Two of the tools (MON-01, MON-03) and the MON-05 checklist are **living documents**:
after they're created you keep editing individual rows — a status moves from
Planned → Ongoing → Completed, a comment gets added — for weeks. There is no
"submit once and freeze." The other two (MON-02 visits, MON-04 attendance) are
**one-shot**: you record the event, and that record is done (a visit can later be
signed off as reviewed, but its content is a snapshot).

---

## Where MON-01 gets its rows (the part that confused people)

The workbook's MON-01 sheet says each column should **"auto-populate from the
Monitoring Plan template in the Mobilization component."** But there is **no tool
called "Monitoring Plan"** in Mobilization. The closest — and the one whose
columns line up (activity, objective, indicators, means-of-verification,
responsible person) — is **MOB-08 Action Planning**. So the platform seeds MON-01
from the community's **approved (finalized) MOB-08 Action Plan**.

Because MOB-08 and MON-01 aren't identical, the seed is **partial by design**:

| MON-01 column | Seeded from MOB-08? |
|---|---|
| Activity | ✅ `activity` |
| Objective | ✅ `objective` |
| Responsible Person/Team | ✅ `responsible_person_team` |
| Means of Verification (MOV) | ✅ `mov` |
| Status | ✅ `status` (defaults to *Planned*) |
| Activity Description | ⬜ blank — MOB-08 has no description column |
| Start / End Date | ⬜ blank — MOB-08 carries a free-text timeline, not dates |
| Frequency of Reporting | ⬜ blank — an M&E-plan field MOB-08 doesn't have |

The blank columns are **editable** — the manager fills them in the tracker. Every
seeded row also stores a `source_link` back to the MOB-08 row it came from,
recording that row's **stable id** (`plan_row_id`) and not just its activity text.

The copy is still not a live link — editing the tracker never changes the Action
Plan — but since 2026-08-26 the tracker has a **"Sync from action plan"** action
that pulls in activities the plan gained after the tracker was created
(W-MON-01-040). That closed a real gap: MON-01 seeded once, at creation, so an
activity added later never arrived, including one a field worker captured on a
handset and a supervisor approved (W-MOB08-040). The workbook gives the sync action
only to MON-03; adding it to MON-01 is a deliberate deviation, recorded here.

Because matching is on the plan row's id rather than its text, renaming an activity
in the plan no longer appends a second tracker row for work already being tracked.
Rows seeded before those ids existed carry no `plan_row_id`; the first sync adopts
them by activity text and back-fills the id, so that fallback narrows over time.

> **Open item for eHA:** confirm that MOB-08 Action Planning is the intended
> "Monitoring Plan" source, or whether a dedicated M&E/Monitoring Plan tool should
> exist in Mobilization. If one is introduced, it slots into the same prefill seam
> (`PlanService.action_plan_rows_for_tracker`) with no rework elsewhere.

MON-03 works the same way but from **MOB-18** (activity, responsible, timeline
seed; the rest blank), with the same "Sync from roadmap" action and the same
id-based matching. The two trackers now differ only in which plan they read — and
since phase 34 that holds on the handset too: one screen, one sheet, one mirror table
and one repository, parameterised by tracker kind, with a separate `tool_code` and a
separate inbox key per kind so a handset built before MON-03 existed is unaffected.

The asymmetry that remains is deliberate: syncing pulls new activities **in**, and
never pushes tracker edits back to the plan. The plan is what was intended; the
tracker is what happened.

---

## The one place the build goes beyond the workbook

The workbook describes MON-01 simply: *"after recording, updates can be made to
each row."* On the web that's just inline editing. But MON-01 is also a **mobile**
tool, and field workers edit rows **offline**, then sync. That needs machinery the
workbook doesn't mention (and doesn't need to — it comes from the architecture and
the mobile SRD, M-MON01-030):

- each row carries a **version number**; an edit is applied only if the version
  still matches, otherwise the device is shown the fresher server row to re-apply
  its change on top (no silent overwrites);
- offline edits ride the **normal sync batch** and are applied + auto-accepted
  server-side (a live document doesn't wait in a review queue);
- every row change is **audited** (who, when, what changed) — the "Row history"
  drawer in the UI.

This is why the code has a bit more structure (`row_version`, `apply_row_patch`,
the sync delta handler) than "edit a cell" would suggest. It is the correct,
offline-safe implementation of the workbook's one-line requirement.

---

## How Reporting will use this (forward look)

The narrative report templates (phases 19–20) don't re-capture anything — they
compute their figures from Monitoring:
- activities table & progress ← **MON-01** tracker rows
- participants / GESI counts ← **MON-04** attendance rows (sex, special-need)
- feedback & challenges ← **MON-02** supervision observations
- handover deliverables ← **MON-03** completed transition activities

That's the whole point of the component: capture execution once, in structured
form, so reports (and DHIS2) are a computation over approved data rather than a
re-typing exercise.
