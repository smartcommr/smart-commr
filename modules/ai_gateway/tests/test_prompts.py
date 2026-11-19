"""
The guardrail contract (SAD §7.3, P-ADR-006).

This file is the one that matters. Everything else about the AI tier is a feature;
this is the promise that lets a sovereignty-constrained programme run a model over
its data at all: **exactly two things reach the model — the facts document and the
section brief.** Not the submissions the facts were computed from, not the author,
not the project, not the scope, not anything a future caller happens to pass.
"""

import json

from ai_gateway import prompts


def _spec(**overrides) -> dict:
    return {"key": "summary_of_activities", "label": "Summary of activities", "help_text": "What the team did this week.", **overrides}


FACTS = {
    "participants": {"total": 3, "by_sex": {"female": 2, "male": 1}},
    "locations_covered": {"names": ["Unguwar Rimi"]},
}


# --- the payload whitelist ------------------------------------------------- #
def test_the_payload_is_the_facts_document_and_the_section_brief_and_nothing_else():
    payload = prompts.build_prompt(report_template="weekly", section_spec=_spec(), facts_document=FACTS)

    assert set(payload) == {"system", "prompt", "prompt_version"}
    # Every substantive line of the prompt traces to one of the two allowed inputs.
    assert json.dumps(FACTS, indent=2, sort_keys=True, default=str) in payload["prompt"]
    assert "Summary of activities" in payload["prompt"]
    assert "What the team did this week." in payload["prompt"]


def test_a_caller_cannot_smuggle_extra_fields_into_the_prompt():
    """The whitelist is applied inside the gateway, so the guarantee does not rest
    on callers passing tidy dicts. Here a caller hands over its whole serialized
    section body — flags, justifications, an actor's name — and none of it lands."""
    leaky = _spec(
        justifications=[{"actor_name": "Amina Lawal", "justification": "phoned the LGA officer"}],
        flags=[{"numeral": "42", "snippet": "42 households in Sabon Gari"}],
        prepared_by="Amina Lawal",
        internal_note="account 0123456789",
    )

    payload = prompts.build_prompt(report_template="weekly", section_spec=leaky, facts_document=FACTS)

    for smuggled in ("Amina Lawal", "phoned the LGA officer", "Sabon Gari", "0123456789", "internal_note"):
        assert smuggled not in payload["prompt"], f"{smuggled!r} reached the model"


def test_normalize_keeps_only_the_three_brief_fields():
    assert set(prompts.normalize_section_spec({"key": "a", "label": "b", "help_text": "c", "extra": "d"})) == set(prompts.SECTION_SPEC_FIELDS)


def test_a_missing_brief_still_produces_a_usable_prompt():
    """A template may declare a section with no help text; the prompt must not carry
    an empty GUIDANCE line, and must still name the section."""
    payload = prompts.build_prompt(report_template="weekly", section_spec={"key": "successes", "label": "Successes"}, facts_document={})

    assert "GUIDANCE:" not in payload["prompt"]
    assert "Successes" in payload["prompt"]


# --- the four rules -------------------------------------------------------- #
def test_the_guardrails_state_all_four_rules():
    """Stated to the model *and* enforced elsewhere — rules 1–3 by the numeric
    post-check (W-REP-003), rule 4 by the human edit gate. The text is asserted
    because a silent deletion during an edit would leave the enforcement in place
    but stop telling the model what is expected of it."""
    system = prompts.GUARDRAILS.lower()

    assert "only what the facts document contains" in system  # 1 — facts only
    assert "do no arithmetic" in system  # 2 — the database writes numbers
    assert "omit what is absent" in system  # 3 — no invented topics
    assert "no markdown" in system  # 4 — structure and language


def test_forward_looking_sections_are_told_to_write_no_figures():
    """Recommendations describe what has not happened, so no facts can ground a
    number there — and an ungrounded numeral in that section would flag on every
    save with nothing to correct it to."""
    for template, section in (("weekly", "recommendations_next_week"), ("monthly", "recommendations_next_steps"), ("activity", "lessons_recommendations")):
        assert "no figures at all" in prompts.resolve(template, section).brief


# --- versioning ------------------------------------------------------------ #
def test_resolution_is_most_specific_first():
    assert prompts.resolve("weekly", "recommendations_next_week").key == "weekly.recommendations_next_week"
    assert prompts.resolve("weekly", "successes").key == "weekly"
    assert prompts.resolve("unknown-template", "unknown-section").key == "default"


def test_prompt_version_names_the_template_and_both_versions():
    """`prompt_version` is what an approved report cites (P-QA-7), so it has to
    identify the instruction set, not merely say "v1"."""
    version = prompts.build_prompt(report_template="handover", section_spec={"key": "key_objectives", "label": "Key objectives"}, facts_document={})["prompt_version"]

    assert version == f"handover@v1/{prompts.LIBRARY_VERSION}"


def test_every_registered_template_carries_a_version():
    assert all(template.version and template.key == key for key, template in prompts.PROMPTS.items())
