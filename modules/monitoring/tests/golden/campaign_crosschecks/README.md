# Campaign-execution cross-checks — golden fixtures

**Cross-repo contract (M-REP-002).** These fixtures are the shared truth for the
REP-07 tally and REP-06 non-compliance cross-check rules (ADD-REP §REP-06/07).
`monitoring.crosschecks.check_tally()` / `check_noncompliance()` and the Flutter
app's on-device validators must both reproduce every `expected` block here
**exactly** — same codes, same paths, same messages, same order. A record the
device accepted must never be refused on arrival for a rule the device could have
caught, and a violating payload must be refused identically on both sides.

Each `*.json` file:

```json
{
  "name": "human label",
  "description": "what rule/edge this pins",
  "tool": "rep07_tally" | "rep06_noncompliance",
  "payload": { ...the capture payload as it rides POST /sync/batch... },
  "expected": {
    "valid": false,
    "violations": [
      { "code": "IMMUNIZED_EXCEEDS_U5",
        "path": "households/22/children_immunized",
        "message": "Immunized cannot exceed children under 5 in household 23." }
    ]
  }
}
```

`path` is the "/"-joined payload path (the convention `forms_engine` validation
errors already use). `message` is the sentence the field worker and the reviewer
see — FR-M-050 quotes it verbatim, so it is part of the contract, not cosmetic.

## Rules pinned here

| Code | Rule |
|---|---|
| `NO_HOUSEHOLDS` | a tally needs ≥1 household; a non-compliance record needs ≥1 row |
| `NEGATIVE_COUNT` | no counter may be negative (household, out-of-house, zero-dose, AFP, vials, revisit) |
| `IMMUNIZED_EXCEEDS_U5` | per household, `children_immunized ≤ children_u5` |
| `VIALS_EXCEED_RECEIVED` | per vaccine, `vials_used + vials_returned ≤ vials_received` |
| `UNKNOWN_VACCINE` | `vaccine` must be a `vaccine_types` code (`nopv2`, `bopv`) |
| `REVISIT_FIELDS_WITHOUT_REVISIT` | revisit details only once `revisited = yes` (M-REP-003) |
| `REVISIT_DATE_REQUIRED` | a household marked revisited must carry its revisit date |
| `ZERO_DOSE_EXCEEDS_IMMUNIZED` | v2: per household, `zero_dose_0_11 + zero_dose_12_59 ≤ children_immunized` |
| `MISSED_EXCEEDS_UNIMMUNIZED` | v2: per household, `children_absent + children_noncompliant ≤ children_u5 − children_immunized` |
| `MISSED_REASON_REQUIRED` | v2: a child absent needs `absent_reason_code`; a non-compliant child needs `noncompliance_reason_code` (the NC-1 form's columns E1/E2) |
| `UNKNOWN_SITE_TYPE` | v2: `out_of_house_sites[].site_type` must be an `out_of_house_site_types` code |
| `REVISIT_UNKNOWN_HOUSEHOLD` | v2: a same-day `revisits[]` row must name a household that missed a child on this tally |

Phase 47 (2026-09-19) added fixtures 07–12 for REP-07 v2 / REP-06 v2. Every v2 rule
is skipped when its fields are absent, so fixtures 01–06 (v1 payloads) are unchanged
and still pin exactly what they pinned. The `revisits[]` rows on a tally reuse the
`REVISIT_FIELDS_WITHOUT_REVISIT` / `REVISIT_DATE_REQUIRED` pair under the path
`revisits/<i>/…`. `household_mark()` (√ / R / N / Rx / —) lives beside the checks and
is mirrored on the device for the card badge — it is derived from the counts, never
captured.

**Do not edit casually** — changing a fixture changes the contract for both
platforms. Add new files to cover new cases rather than mutating existing ones,
and tell the mobile team in the same commit.
