# Phase 54 — Edit and delete for geography, registries and option lists

## Status: ☑ done (backend + web)

## Goal
Settings → Reference Data can edit and delete geography (state, LGA, ward, settlement), the registries (regulatory authorities, organizations, health facilities) and option-list vocabularies. Asked for 2026-10-12. The API already had PATCH / DELETE / activate for most of it; the web had no edit or delete for geography, no edit for registries, an unconfirmed registry delete, and no way to rename or delete a vocabulary. Deleting also had holes that made a Delete button unsafe.

## Requirement IDs
W-SYS-010, W-SYS-011 (deactivate, never hard-delete once referenced), W-SYS-012 (codes; registries reach mobile through the sync stream), W-SYS-013, W-SYS-014 (inline edit, activate toggle, referenced count), M-SYS-011 (reference stream).

## Depends on
2 (refdata), 30 (reference-data propagation).

## Tasks
- [x] Reference count completed: screenings (state/LGA/ward/settlement) and DIP headers (state/LGA/ward) from `mobilization`; a ToR's location from `organization`; geo-scope assignments (soft ids) through `identity.geo_scope_reference_count`
- [x] "Deep" checkers (`register_reference_checker(..., deep=True)`), consulted only before a delete: a submission whose payload carries a geo or registry id (`workflow.submissions_referencing`)
- [x] `_delete` catches `ProtectedError`/`IntegrityError` → the same "in use; deactivate it instead" refusal, never a 500
- [x] `ReferenceDeletion` (migration `refdata.0007`): a hard delete writes one; `reference_delta` folds it into `high_water` and emits it as a tombstone, so a device that was current still drops the row
- [x] Editing: a code change is refused (VALIDATION_ERROR) instead of silently ignored; a health facility's LGA can be set, changed and cleared (`lga_id`), and the list shows its LGA; reorder is audited
- [x] Web: `ConfirmDialog` (`components/ui/confirm-dialog.tsx`); `EditEntryDialog` (code read-only); `entryActions` row menu — Edit / Deactivate–Activate / Delete, with Delete disabled and the count shown for a referenced row, and absent beyond Edit for a system row; Geography columns, Registries table and the vocabulary header all use it; Edit / Delete vocabulary
- [x] Tests: `refdata/tests/test_edit_delete.py`, checker tests in mobilization, organization and workflow; vitest `GeographyTab.test.tsx`, `RegistriesTab.test.tsx`; e2e `17-reference-data-edit.spec.ts`

## Acceptance
- [x] An unused ward can be renamed and deleted from the Geography tab; an LGA with communities offers Deactivate, not Delete
- [x] A registry entry can be edited and is deleted only after confirming
- [x] A vocabulary can be renamed and (when unbound and unreferenced) deleted
- [x] `make test`, `make lint`, `make lint-imports` pass

## Notes / decisions log
- **Unchanged rules (SRD, settled):** hard delete only for a row nothing references; system rows are relabel-only; codes are immutable; option *items* are retired, never deleted.
- **Why a deletion table.** The mobile app replaces its reference snapshot whenever the server says something changed — but a delete moved no `updated_at`, so a device that was already current never re-pulled and kept offering the deleted entry. The table is what moves the high-water. Tombstones for `country` and `option_list` kinds are ignored by the app today and harmless.
- **The submission scan is a text match** on the payload JSON, run per delete, not per listed row; the list's `referenced_count` can therefore read 0 for a row a submission names, and the delete is refused with the in-use message.
- Not done (no one asked, and the SRD's open items stand): Country CRUD and creating a State in the UI; moving a geo node to another parent; update semantics for imports.
