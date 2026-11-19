"""
AIDraftJob — one request for one machine-drafted prose block (SAD §7.3).

The row is the **provenance record** the approval audit cites: which model wrote
the text, under which prompt-template version, against which facts version
(P-QA-7). It outlives the draft it produced on purpose — a manager may rewrite
every sentence, and the record that a model was involved at all must survive that.

`report_id` is a **soft UUID reference**, not an FK. `ai_gateway` sits *below*
`reporting` in the layering precisely so the dependency runs one way: reporting
calls down into the gateway, and the gateway never learns what a report is
(W-BE-001). The consequence is deliberate — the gateway cannot write the draft
back, so the calling surface collects it, which is the same shape as a human
accepting a suggestion.
"""

from django.db import models

from common.mixins import ModelMixin

from .enums import DraftStatus, JobSurface


class AIDraftJob(ModelMixin):
    # The record the draft was requested for — a report instance under Tier A, an
    # attendance sheet under Tier B. `surface` says which, so one table serves both
    # without the gateway holding a foreign key into either module.
    surface = models.CharField(max_length=32, choices=JobSurface.choices, default=JobSurface.REPORT, db_index=True)
    subject_id = models.UUIDField(db_index=True)
    section = models.CharField(max_length=64)

    status = models.CharField(max_length=16, choices=DraftStatus.choices, default=DraftStatus.PENDING, db_index=True)
    # Pinned at request time, not read from settings at display time: a report
    # approved last month must keep naming the model that actually wrote it.
    model_tag = models.CharField(max_length=128)
    prompt_version = models.CharField(max_length=128)
    facts_version = models.PositiveIntegerField(default=0)

    # The exact payload that went to the model, frozen when the job was requested.
    # Storing it (rather than rebuilding it in the worker from stored inputs) means
    # `prompt_version` cannot drift from the text it names across a mid-flight
    # redeploy — and it makes the guardrail assertion checkable against the row.
    system_prompt = models.TextField(blank=True)
    prompt = models.TextField(blank=True)

    # The photograph a vision job transcribed (Tier B) — a soft reference to a
    # media_svc object, for the same layering reason `subject_id` is soft. Null on a
    # text job, which has no input beyond the prompt above.
    input_media_id = models.UUIDField(null=True, blank=True)

    draft_text = models.TextField(blank=True)
    # A vision job's output is a table, not prose: `draft_text` keeps the model's raw
    # answer verbatim (provenance — what it actually said) and `result` keeps the
    # structure the caller reads, normalized against the contract it asked for.
    # `notes` records how the input was prepared: which preprocessing steps ran, and
    # by how much the page was deskewed. All three are provenance for a transcription
    # a reviewer will be asked to trust (P-ADR-007).
    result = models.JSONField(default=dict, blank=True)
    notes = models.JSONField(default=dict, blank=True)
    error = models.CharField(max_length=500, blank=True)
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["subject_id", "section"])]

    def __str__(self) -> str:
        return f"AI draft {self.section} <{self.surface} {self.subject_id}> — {self.status}"
