# Phase 51 — Report Studio: accept every AI enhancement at once; back to top

## Status: ☑ done (web)

## Goal
At the foot of an Activity Report in the Studio, one button adopts every clean AI-enhanced section, instead of "Use this text" section by section; and a floating button returns a reviewer from the bottom of a long report to the top. Asked for 2026-10-08.

## Requirement IDs
W-REP-011 (enhanced narrative), W-REP-005, W-UI-001.

## Depends on
37 (AI enhanced narratives).

## Tasks
- [x] `planAcceptAll(report)` — the per-section rule (not failed, has text, no open number flag) plus "already the author's text" → `{accept, skipped[]}` with a reason for each skipped section
- [x] `AcceptAllEnhancementsButton` at the foot of the editor, after the evidence: one confirmation listing what is left as it is, **one** PATCH of `sections` (so the numeric check runs once and the history records one edit)
- [x] Shared `BackToTop` (`components/ui/back-to-top.tsx`): fixed bottom-right, appears after one viewport, smooth-scrolls the window (the shell's `<main>` is not a scroll container), hidden from AT while invisible
- [x] Tests: `Enhancement.test.tsx`, `back-to-top.test.tsx`

## Acceptance
- [x] Accept-all sends exactly the clean sections in one call; disabled when nothing is left; absent for a reader who cannot edit or with no enhancement

## Notes / decisions log
- No backend change: the existing `PATCH /reports/{template}/{id}` already takes several sections at once and re-runs the numeric check on the whole body.
