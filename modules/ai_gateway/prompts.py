"""
Versioned prompt templates — a pure module, no ORM, no service.

The contract this file encodes is the whole reason the AI tier is allowed near a
donor report (SAD §7.3): **the model writes sentences, the database writes
numbers.** Four rules carry it, and all four are stated to the model *and*
enforced somewhere that does not depend on the model obeying them:

    only the provided facts   → reporting's numeric post-check (W-REP-003)
    no arithmetic             → same check: a computed figure is a numeral the
                                facts document does not contain
    omit absent topics        → an empty facts section grounds nothing, so an
                                invented paragraph flags on every numeral in it
    follow structure/language → the human edit-and-approve gate

Versioning is the point of the registry. `prompt_version` is stamped on every
AIDraftJob and cited in the approval audit, so "which instructions produced this
paragraph" is answerable a year later. Editing a template's text therefore means
**bumping its version**, never rewriting history — the same discipline the form
engine applies to published schemas.

Resolution is most-specific-first: `<template>.<section>` → `<template>` →
`default`. A section that needs nothing special simply inherits, which is why the
registry is short rather than sixteen near-identical entries.
"""

import json
from dataclasses import dataclass
from typing import Any, Optional

# Bumped when the shared guardrail block below changes. Individual templates carry
# their own version; a job's `prompt_version` names both.
LIBRARY_VERSION = "v1"

# The section-spec keys a prompt may see. This is a **whitelist, not a filter of
# convenience**: it is what makes "the payload contains only the facts document and
# the section spec" a property of the gateway rather than a promise about callers.
SECTION_SPEC_FIELDS = ("key", "label", "help_text")

GUARDRAILS = """You are drafting one section of an official programme report for a public-health
organisation. You will be given a FACTS document and a SECTION brief.

Rules — all four are checked mechanically after you answer:
1. Use only what the FACTS document contains. Never introduce a figure, name, date,
   place or event that is not in it.
2. Do no arithmetic. Do not total, subtract, average or convert anything. If a
   number is not written in the FACTS document, it does not belong in your text.
3. Omit what is absent. If the FACTS document holds nothing for a topic the brief
   mentions, leave that topic out rather than describing it in general terms.
4. Write plain professional English prose in short paragraphs. No headings, no
   bullet lists, no markdown, no preamble such as "Here is the draft".

If the FACTS document supports nothing at all for this section, reply with the
single word: NONE"""


@dataclass(frozen=True)
class PromptTemplate:
    """One versioned instruction set. `brief` is appended after the shared
    guardrails and before the facts; it says what *this* kind of section is for."""

    key: str
    version: str
    brief: str

    @property
    def identifier(self) -> str:
        """What lands in `AIDraftJob.prompt_version` and the approval audit."""
        return f"{self.key}@{self.version}/{LIBRARY_VERSION}"


DEFAULT = PromptTemplate(
    key="default",
    version="v1",
    brief="Describe what the facts show for this section, in the order the facts present it.",
)

# Per-template voice. Each report answers a different question, and the brief is
# what stops a weekly operational note from reading like a closure document.
_TEMPLATE_BRIEFS = {
    # Phase 38 (W-REP-012): the weekly and the monthly are roll-ups. Their FACTS carry
    # a `reports` digest — one approved activity report per entry, attributed by
    # community and officer — and the totals the platform summed from them.
    "weekly": (
        "This is one week of field operations for a project, rolled up from the approved activity reports in the FACTS `reports` digest. "
        "Report what happened this week, concretely and without commentary. Attribute every claim to the community and officer the entry names; "
        "use only the totals the FACTS already give and never add or compare figures yourself."
    ),
    "activity": "This is a report on a single activity. Stay on that activity: what it was, who took part, what it produced.",
    "monthly": (
        "This is a month's narrative for a project, rolled up from the approved activity reports in the FACTS `reports` digest, with the month's "
        "approved weekly reports in `weekly_reports` as context. Summarise across the month rather than listing each day; use only the totals the "
        "FACTS already give and never add or compare figures yourself."
    ),
    "handover": "This is a programme handover document. Write for the receiving institution: what is being transferred and in what state.",
    # W-REP-011 — a synthesis over several approved field reports. The FACTS carry a
    # `reports` digest, one entry per report with its community, period and the
    # officer's own sections; claims must stay attributed and figures never merged.
    "project_synthesis": (
        "This synthesises several approved field reports for one project and period. Attribute every claim to the community and "
        "period of the report it came from, as the FACTS name them. Never merge, add or compare figures across reports."
    ),
    # W-REP-011 — an enhanced narrative of one field report. The officer's own words
    # for the section arrive in the GUIDANCE; the FACTS stay the only source of figures.
    **{
        f"enhance.{code}": (
            "A field officer's own text for this section is quoted in the GUIDANCE. Expand it into complete professional prose: "
            "keep every claim the FACTS support, drop any claim the FACTS contradict, and add no figure that is not in the FACTS. "
            "Keep the officer's meaning; improve the writing."
        )
        for code in ("weekly", "monthly", "activity")
    },
}

# Forward-looking sections need one extra rule. Recommendations describe what has
# not happened yet, so there are no facts to ground a figure in — and a numeral in
# a sentence about next week would flag on every save with nothing to correct it to.
_FORWARD_LOOKING = "Recommend what should follow from the facts. Write no figures at all here: this section is about what has not happened yet."

PROMPTS: dict[str, PromptTemplate] = {
    "default": DEFAULT,
    # The roll-up briefs were rewritten in phase 38 → v2; every other brief is still v1.
    **{key: PromptTemplate(key=key, version=("v2" if key in ("weekly", "monthly") else "v1"), brief=brief) for key, brief in _TEMPLATE_BRIEFS.items()},
    **{
        key: PromptTemplate(key=key, version="v1", brief=_FORWARD_LOOKING)
        for key in (
            "weekly.recommendations_next_week",
            "monthly.recommendations_next_steps",
            "activity.lessons_recommendations",
            "project_synthesis.recommendations",
            "enhance.weekly.recommendations_next_week",
            "enhance.monthly.recommendations_next_steps",
            "enhance.activity.lessons_recommendations",
        )
    },
    "project_synthesis.executive_summary": PromptTemplate(
        key="project_synthesis.executive_summary",
        version="v1",
        brief="One paragraph. What the period delivered across the reports in the FACTS, attributed to where it happened. No list, no figures the FACTS do not carry.",
    ),
}


# --------------------------------------------------------------------------- #
# Tier B — table transcription (SAD §13.2)
# --------------------------------------------------------------------------- #
# The drafting guardrails above keep a model from inventing facts about numbers it
# was given. This one keeps a model from inventing *characters it cannot read*, and
# it is a different instruction set for a different failure: the prototype's decisive
# finding was a misread name carried at 0.88 confidence (§13.3). Nothing in a prompt
# can prevent that. What a prompt can do is stop the model compounding a misread with
# a normalization — "Ibrahin" silently titled to "Ibrahim", a 10-digit phone padded to
# 11 — because a corrected-looking cell is one the reviewer's eye slides over.
#
# So: transcribe, do not repair. Null with low confidence instead of guessing. The
# validators and the human do the rest (P-ADR-007).
EXTRACTION_VERSION = "v1"

EXTRACTION_GUARDRAILS = """You transcribe handwritten tables from photographs of paper forms. You are a
transcriber, not an interpreter.

Rules:
1. Copy exactly what is written, character for character. Do not correct spelling,
   capitalisation, or punctuation. Do not expand abbreviations. Do not reformat
   numbers, dates or phone numbers, and never add or remove a digit.
2. If a cell is empty, illegible, or you are unsure what it says, return null for it
   with a low confidence. A null is useful; a guess is not.
3. Never invent a row. Return exactly the rows that carry writing, in the order they
   appear on the page, top to bottom.
4. Give every cell an honest confidence between 0 and 1 — how sure you are that your
   characters match the page, not how plausible the value looks.
5. Answer with JSON only. No explanation, no markdown, no preamble."""


def _field_line(field: dict) -> str:
    hint = str(field.get("hint") or "").strip()
    return f"  {field['key']} — {field['label']} ({field['type']})" + (f". {hint}" if hint else "")


def extraction_identifier() -> str:
    """What lands in the extraction job's `prompt_version`."""
    return f"extract_table@{EXTRACTION_VERSION}/{LIBRARY_VERSION}"


def build_extraction_prompt(*, contract: dict) -> dict:
    """The complete vision payload → `{system, prompt, prompt_version}`.

    The only input is the caller's **contract** — column keys, labels and types. No
    community, no project, no attendee list to "check against", no prior extraction
    of the same sheet. A model that is shown an expected answer will produce it, and
    a transcription that agrees with what we already believed is worthless.
    """
    columns = contract.get("columns") or []
    header_fields = contract.get("header_fields") or []
    row_label = contract.get("row_label") or "row"

    lines = [
        f"Transcribe the table in this photograph. Each {row_label} of the table becomes one entry in `rows`.",
        "",
        "COLUMNS (use these exact keys):",
        *[_field_line(c) for c in columns],
    ]
    if header_fields:
        lines += [
            "",
            "HEADER FIELDS (printed or written outside the table; null if not present):",
            *[_field_line(f) for f in header_fields],
        ]
    lines += [
        "",
        "Answer with exactly this JSON shape:",
        json.dumps(
            {
                "header": {f["key"]: {"value": None, "confidence": 0.0} for f in header_fields},
                "rows": [{"cells": {c["key"]: {"value": None, "confidence": 0.0} for c in columns}}],
            },
            indent=2,
        ),
    ]
    return {"system": EXTRACTION_GUARDRAILS, "prompt": "\n".join(lines), "prompt_version": extraction_identifier()}


def resolve(report_template: str, section_key: str) -> PromptTemplate:
    """Most-specific template for a section: `<template>.<section>` → `<template>`
    → `default`. Never returns None — every section is draftable under the default."""
    for candidate in (f"{report_template}.{section_key}", str(report_template or "")):
        found = PROMPTS.get(candidate)
        if found:
            return found
    return DEFAULT


def normalize_section_spec(section_spec: Optional[dict]) -> dict:
    """The section brief, reduced to the whitelisted fields.

    Applied inside the gateway rather than trusted from the caller: the guardrail
    that nothing but facts and a section brief reaches a model has to hold even
    when a future caller passes its whole serialized section body.
    """
    spec = section_spec or {}
    return {field: str(spec.get(field) or "") for field in SECTION_SPEC_FIELDS}


def build_prompt(*, report_template: str, section_spec: Optional[dict], facts_document: Any) -> dict:
    """The complete model payload → `{system, prompt, prompt_version}`.

    Exactly two inputs reach it: the facts document, verbatim, and the whitelisted
    section brief. No submissions, no user record, no scope object, no free-text the
    facts builder did not already put in the document.
    """
    template = resolve(report_template, (section_spec or {}).get("key", ""))
    spec = normalize_section_spec(section_spec)
    facts_json = json.dumps(facts_document if facts_document is not None else {}, indent=2, sort_keys=True, default=str)

    prompt = "\n".join(
        [
            f"SECTION: {spec['label'] or spec['key']}",
            f"BRIEF: {template.brief}",
            *([f"GUIDANCE: {spec['help_text']}"] if spec["help_text"] else []),
            "",
            "FACTS (the only source you may use):",
            facts_json,
            "",
            f"Write the {spec['label'] or spec['key']} section now.",
        ]
    )
    return {"system": GUARDRAILS, "prompt": prompt, "prompt_version": template.identifier}
