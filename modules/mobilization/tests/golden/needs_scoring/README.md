# Needs deficit scoring — golden fixtures

**Cross-repo contract (SRD-M M-NFR-007).** These fixtures are the shared truth
for the MOB-09 deficit scoring spec (SRD §"MOB-09 Appendix"). The Django
`mobilization.scoring.score()` function and the Flutter app must both reproduce
every `expected` block here **byte-for-byte** (normalized scores within 1e-9).

Each `*.json` file:

```json
{
  "name": "human label",
  "description": "what spectrum/edge this pins",
  "weights": null,                 // null → v1 DEFAULT_WEIGHTS; else a full weight-set
  "sections": { ...assessment payload (flat indicator→value)... },
  "expected": {
    "sector_scores": { "health": 8.0, ... },   // raw Σ weight×deficit
    "max_possible":  { "health": 8.0, ... },
    "normalized":    { "health": 1.0, ... },    // sector_score / max_possible
    "suggested_ranking": ["health", "wash", ...] // normalized desc, canonical tie-break
  }
}
```

**Do not edit casually** — changing a fixture changes the contract for both
platforms. Add new files to cover new cases rather than mutating existing ones.
