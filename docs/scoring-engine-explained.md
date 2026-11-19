# The Needs Deficit Scoring Engine — Plain-English Guide

> A non-technical explanation of how the Community Needs Assessment (MOB-09) and
> the automatic priority-scoring engine work together, and why the results can be
> trusted. Written to be read aloud to eHA / non-engineers.
>
> The authoritative technical spec lives in `docs/srd/srd_web.md`
> (§"MOB-09 Appendix — Needs deficit scoring specification"); the implementation
> is `modules/mobilization/scoring.py`, verified against a shared golden-fixture
> corpus in `modules/mobilization/tests/golden/needs_scoring/`.

---

## TL;DR

The **needs assessment** captures the situation in a community. The **scoring
engine** reads those answers and automatically works out **which of the five
sectors the community needs help with most**, as a consistent 0–100% "deficit"
per sector, ranked worst-first. A person can override the ranking, but must give
a reason, and both the machine's suggestion and the human's final call are kept.

The five sectors: **Health · WASH (water & sanitation) · Education · Livelihood · Protection.**

---

## 1. The needs assessment — the raw material

A field worker visits a community and fills in a long questionnaire (sections
A–H) covering the five sectors. Most questions are simple:

- *Is there a health facility? Is it functional?*
- *Is there safe water? What are the water sources?*
- *Are schools available and functional?*
- *Roughly how many households are vulnerable?*
- *Any child-protection concerns? Is GBV present?*

On its own this is just a pile of answers. A human reading it would struggle to
say "the biggest problem here is X" without a lot of squinting. **The scoring
engine makes that judgement automatically, the same way every time.**

---

## 2. The core idea — measure the *gap*, not the *good*

The engine doesn't score how well-off a community is. It scores what is
**missing or wrong**. Every relevant question becomes a **deficit** between
**0 (no problem)** and **1 (full problem)**:

| Question type | How the deficit is read |
|---|---|
| **Availability (Yes/No)** — "Is there safe water?" | **No → 1** (a gap), Yes → 0 |
| **Problem (Yes/No)** — "Is GBV present?", "Child-protection concerns?" | **Yes → 1** (the yes *is* the problem), No → 0 |
| **Functional / Non-functional** | Non-functional → 1, Functional → 0 |
| **Reliable / Unreliable** (water) | Unreliable → 1 |
| **Sanitation ladder** | Improved 0 · Basic 0.25 · Limited 0.5 · Unimproved 0.75 · Open defecation 1 |
| **Water sources** | 1 if **no** clean/improved source is used; 0 if at least one is |
| **School status** | the **share** of the community's schools that aren't functioning |
| **Common diseases** | 1 if **3 or more** diseases are reported |
| **Vulnerable households** | 1 if it is **more than 10% of the population** |
| **Unemployment** | 1 if "Unemployed" is among the economic activities |

So every question turns into a number from 0 to 1 saying "how much of a problem
is this."

---

## 3. Weights — some gaps matter more than others

A missing health facility matters more than a missing computer skill. So each
question carries a **weight** (these are the numbers on the *Settings → Scoring
Weights* screen — e.g. "safe water available" = 3, "waste disposal" = 1).

For each sector, the engine calculates:

> **sector score = Σ ( each question's weight × its deficit )**

A sector where many heavily-weighted things are missing piles up a high score.

---

## 4. Normalizing — making sectors comparable

Health has different questions than Protection, so their raw totals aren't
directly comparable. The engine divides each sector's score by the **most it
could possibly score** (if everything in it were broken):

> **normalized deficit = sector score ÷ maximum possible score → shown as 0–100%**

Now all five sectors are on the same scale. The engine **ranks them worst-first**
and pre-selects the top one as suggested **Priority #1**. That is the automatic
"here's what this community needs most" — with no manual tallying.

---

## 5. A worked example — WASH for "Demo Settlement"

The WASH sector has five questions. Suppose the answers were:

| Question | Answer | Deficit | Weight | Weight × deficit |
|---|---|---:|---:|---:|
| Safe water available | No | 1.0 | 3 | 3.0 |
| Sanitation status | Unimproved | 0.75 | 2 | 1.5 |
| Water reliability | Unreliable | 1.0 | 2 | 2.0 |
| Waste disposal ok | No | 1.0 | 1 | 1.0 |
| Improved water source | none selected | 1.0 | 2 | 2.0 |
| **Totals** | | | **10** (max) | **9.5** (score) |

Normalized WASH deficit = **9.5 ÷ 10 = 0.95 → 95%.**

It falls just short of 100% only because sanitation was "Unimproved" (0.75)
rather than "Open defecation" (1.0). Livelihood, where every gap was maxed out,
scored the full **100%** and became the suggested #1 priority.

---

## 6. One clever detail — conditional questions

Some questions only make sense sometimes. "Is the health facility *functional*?"
is meaningless if there is **no facility at all**. So when a community reports no
facility, the engine **drops that question entirely** — it counts neither as a
gap nor toward the maximum. This keeps the percentages honest (Health's ceiling
is 10 when a facility exists, 8 when it doesn't).

---

## 7. Where the two tools meet

The needs assessment **captures**; the scoring engine **interprets**. They join
at two moments:

1. **On approval** of an assessment, the engine runs over the answers and stores,
   on the assessment record: the per-sector scores, the suggested ranking, and
   *which version of the weights* was used.
2. **On the detail screen**, a reviewer sees those results as bars and a ranking,
   and may **override** the suggested priority order. The system then:
   - **requires a written justification** for any change, and
   - keeps **both** the machine's suggestion **and** the human's final ranking.

So the automation guides the decision without overruling human judgement, and
the reasoning is fully auditable.

---

## 8. Two guarantees that make it trustworthy

**A. Editable, but versioned — history never changes underneath you.**
An authorised manager can retune the weights on the *Scoring Weights* screen.
Publishing does **not** rewrite the current weights — it creates a **new
version**. Every assessment records the version it was scored under, so
assessments done last month keep last month's numbers. (You can watch a live
preview re-score a sample community as you edit, before publishing.)

**B. Phone and server always agree — or it flags.**
The mobile app scores offline in the field using the **exact same rulebook**
(the engine ships its weights and rules down to the phones). When the phone
syncs, the **server recomputes the scores independently** and compares them to
the phone's. Because both run identical logic, they should always match; if they
ever differ, the record is **flagged for review** rather than either side being
silently trusted, and the server's value is treated as authoritative.

---

## 9. One-sentence summary for eHA

> The needs assessment asks *"what is the situation in this community?"*; the
> scoring engine turns those answers into a consistent, weighted, comparable
> *"here is the biggest gap — and why,"* which a field officer can then confirm
> or deliberately override on the record.

---

## Appendix — the five sectors and their v1 default weights

| Sector | Questions (weight) |
|---|---|
| **Health** | health facility available (3) · facility functional (2, conditional) · health workers available (2) · access to services (2) · common diseases ≥3 (1) |
| **WASH** | safe water available (3) · sanitation status (2) · water reliability (2) · improved water source (2) · waste disposal (1) |
| **Education** | schools available (3) · school status (2) · teachers available (2) · learning resources (1) |
| **Livelihood** | food available (3) · roads/markets access (2) · vulnerable households >10% (2) · unemployment (1) |
| **Protection** | GBV present (3) · child-protection concerns (2) · protection mechanisms (2) · safety & security (2) · rights awareness (1) |

*These are the v1 defaults from the SRD and can be re-tuned per instance;
each edit publishes a new version.*
