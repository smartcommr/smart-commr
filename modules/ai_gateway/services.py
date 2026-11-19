"""
AI Gateway service layer — the module's public interface (W-BE-001), and the
single choke point for every prompt the platform ever sends a model (P-ADR-006,
SAD §5.5/§6.2).

Three things live here and nowhere else:

  * **capability advertisement.** `capabilities()` is the one answer to "does this
    instance have AI", consumed by the API, the frontend's gating, and every
    calling service. `AI_TIER=none` is a supported configuration, not an error
    state: the envelope simply reports no capabilities and callers degrade.
  * **the prompt boundary.** Callers hand over a facts document and a section
    brief. They cannot hand over anything else — `prompts.build_prompt` whitelists
    what reaches the model, so the privacy surface is one function rather than a
    convention spread across calling modules. Tier B's boundary is narrower still:
    an extraction is handed one image and a column contract, never the records the
    sheet is about (SAD §13.2).
  * **job orchestration.** Drafting is a background job because CPU inference is
    minutes-per-draft on the reference hardware (SAD §8.1). Vision extraction is one
    for the same reason.

**Direction of dependency.** `ai_gateway` sits *below* `reporting` and `monitoring`:
they call down, the gateway never calls back. So the gateway does not write a draft
or a transcription into anything — it records the output on the job and the calling
surface collects it. That is the correct shape anyway: a machine draft is a
suggestion, and something with a permission check and a review gate in front of it
decides whether it lands. It sits *above* `media_svc`, and only for this reason: a
vision job must read the photograph it was pointed at, and the sanctioned way to get
bytes out of object storage is that module's service (P-ADR-008).
"""

import json
import logging
from typing import Any, Iterable

from django.conf import settings
from django.core.cache import cache
from django.utils import timezone

from audit.services import AuditService, AuditVerb
from identity.services import authorize

from . import prompts, tables
from .client import InferenceError, OllamaClient
from .enums import AITier, DraftStatus, JobSurface
from .models import AIDraftJob

logger = logging.getLogger(__name__)

_ENTITY = "ai_gateway.AIDraftJob"

# A reachability probe opens a socket, so the answer is cached briefly: the
# capabilities endpoint is read on every Studio page load, and a sidecar's up/down
# state does not change second to second.
_REACHABLE_CACHE_KEY = "ai_gateway:reachable"
_VISION_REACHABLE_CACHE_KEY = "ai_gateway:vision-reachable"
_REACHABLE_CACHE_SECONDS = 30


def _tier() -> str:
    tier = str(getattr(settings, "AI_TIER", AITier.NONE) or AITier.NONE).strip().lower()
    return tier if tier in AITier.values else AITier.NONE


def text_model_tag() -> str:
    return str(getattr(settings, "AI_TEXT_MODEL", "") or "")


def vision_model_tag() -> str:
    return str(getattr(settings, "AI_VISION_MODEL", "") or "")


def build_client() -> OllamaClient:
    """The configured inference client. A seam, not a factory for its own sake:
    tests substitute one object instead of patching a transport."""
    return OllamaClient(
        base_url=str(getattr(settings, "AI_OLLAMA_URL", "")),
        model_tag=text_model_tag(),
        timeout=int(getattr(settings, "AI_REQUEST_TIMEOUT_SECONDS", 600)),
        auth_token=str(getattr(settings, "AI_OLLAMA_AUTH_TOKEN", "") or ""),
    )


def build_vision_client() -> OllamaClient:
    """Same client, the vision tag. Two tags rather than one because the tier pins a
    7–9B text model and a VLM separately — and both land in provenance, so a report
    and a transcription can never end up citing each other's model."""
    return OllamaClient(
        base_url=str(getattr(settings, "AI_OLLAMA_URL", "")),
        model_tag=vision_model_tag(),
        timeout=int(getattr(settings, "AI_REQUEST_TIMEOUT_SECONDS", 600)),
        auth_token=str(getattr(settings, "AI_OLLAMA_AUTH_TOKEN", "") or ""),
    )


class AIGatewayService:
    # -- capabilities (SAD §5.5) -------------------------------------------- #
    @staticmethod
    def capabilities(requester: Any = None) -> dict:
        """What this instance can do. Never 503s — "nothing" is a valid, expected
        answer, and the frontend renders it as absence rather than failure."""
        if requester is not None and not getattr(requester, "is_authenticated", False):
            return {"success": False, "message": "Authentication required.", "error_code": "UNAUTHORIZED"}
        return {"success": True, "message": "AI capabilities.", "data": AIGatewayService.capability_map()}

    @staticmethod
    def capability_map() -> dict:
        """The capability envelope as a plain dict — what other services branch on.

        `drafting` is what the tier *offers*; `reachable` is whether the sidecar is
        answering right now. They are separate because an operator who enabled the
        profile deserves "the model is not responding", not a silently missing
        button.
        """
        tier = _tier()
        drafting = tier in (AITier.A, AITier.B)
        # Tier B without a pinned VLM tag is a half-configured instance, and the
        # honest answer is "no vision" — advertising the paper path would put a button
        # on the attendance list that fails inside a worker minutes later.
        vision = tier == AITier.B and bool(vision_model_tag())
        data = {
            "tier": tier,
            "tier_label": AITier(tier).label,
            "drafting": drafting,
            "vision": vision,
            "model_tag": text_model_tag() if drafting else "",
            "vision_model_tag": vision_model_tag() if vision else "",
            "prompt_library_version": prompts.LIBRARY_VERSION,
            "reachable": False,
            "vision_reachable": False,
            "message": "The AI tier is not enabled on this instance.",
        }
        if not drafting:
            return data
        data["reachable"] = AIGatewayService._reachable()
        data["message"] = (
            f"Drafting with {data['model_tag']}."
            if data["reachable"]
            else f"The inference server is not answering, or {data['model_tag']} has not been pulled yet."
        )
        if vision:
            data["vision_reachable"] = AIGatewayService._reachable(vision=True)
        return data

    @staticmethod
    def _reachable(*, vision: bool = False) -> bool:
        key = _VISION_REACHABLE_CACHE_KEY if vision else _REACHABLE_CACHE_KEY
        cached = cache.get(key)
        if cached is not None:
            return bool(cached)
        reachable = (build_vision_client() if vision else build_client()).available()
        cache.set(key, reachable, _REACHABLE_CACHE_SECONDS)
        return reachable

    # -- drafting (SAD §7.3) ------------------------------------------------ #
    @staticmethod
    def draft_section(
        requester: Any,
        *,
        permission: str,
        subject_id: Any,
        report_template: str,
        section_spec: dict,
        facts_document: Any,
        facts_version: int = 0,
        surface: str = "report",
        ip=None,
    ) -> dict:
        """Queue one facts-grounded draft (FR-W-070 step 3).

        `permission` comes from the calling surface rather than being hardcoded
        here: the gateway is shared, and Tier B's attendance extraction is gated by
        a different permission entirely. It is still enforced *here* — a service
        below the caller does not take authorization on trust (W-SYS-002).
        """
        if not AIGatewayService.capability_map()["drafting"]:
            return {"success": False, "message": "AI drafting is not enabled on this instance.", "error_code": "SERVICE_UNAVAILABLE"}
        auth = authorize(requester, permission)
        if not auth["success"]:
            return auth

        payload = prompts.build_prompt(report_template=report_template, section_spec=section_spec, facts_document=facts_document)
        job = AIDraftJob.objects.create(
            surface=surface,
            subject_id=subject_id,
            section=str((section_spec or {}).get("key") or "")[:64],
            status=DraftStatus.PENDING,
            model_tag=text_model_tag(),
            prompt_version=payload["prompt_version"],
            facts_version=int(facts_version or 0),
            system_prompt=payload["system"],
            prompt=payload["prompt"],
            created_by=requester if getattr(requester, "pk", None) else None,
        )
        AuditService.record(
            actor=requester,
            verb=AuditVerb.CREATE,
            entity_type=_ENTITY,
            entity_id=job.id,
            metadata={
                "surface": surface,
                "subject": str(subject_id),
                "section": job.section,
                "model_tag": job.model_tag,
                "prompt_version": job.prompt_version,
                "facts_version": job.facts_version,
            },
            ip=ip,
        )
        AIGatewayService._enqueue(job)
        job.refresh_from_db()
        return {"success": True, "message": "Draft queued.", "http_status": 202, "data": AIGatewayService.job_dict(job)}

    @staticmethod
    def _enqueue(job: AIDraftJob) -> None:
        """Hand the job to Celery; with no broker reachable, run it inline so the
        flow still completes — the fallback the facts builder already establishes.
        Inline means a request thread waits on the model, which is precisely why a
        real deployment runs a worker."""
        from .tasks import run_draft_job

        try:
            run_draft_job.delay(str(job.id))
        except Exception:  # noqa: BLE001 — no broker: draft now rather than leave it queued forever
            logger.warning("Could not enqueue AI draft job %s; drafting inline", job.id)
            AIGatewayService.run_draft_job(job.id)

    @staticmethod
    def run_draft_job(job_id: Any, client=None) -> dict:
        """Task entry point: call the model and record the outcome.

        Never raises. A failed draft is a recorded state the Studio shows and the
        user retries — not an exception that disappears into a worker log.
        """
        job = AIDraftJob.objects.filter(id=job_id).first()
        if not job:
            return {"success": False, "message": "Draft job not found.", "error_code": "NOT_FOUND"}
        if job.status in (DraftStatus.DONE, DraftStatus.FAILED):
            return {"success": True, "message": "Draft job already finished.", "data": AIGatewayService.job_dict(job)}

        AIDraftJob.objects.filter(id=job.id).update(status=DraftStatus.RUNNING, started_at=timezone.now(), error="")
        try:
            text = (client or build_client()).generate(
                system=job.system_prompt,
                prompt=job.prompt,
                max_tokens=int(getattr(settings, "AI_DRAFT_MAX_TOKENS", 800)),
            )
        except InferenceError as exc:
            logger.warning("AI draft job %s failed: %s", job.id, exc)
            AIDraftJob.objects.filter(id=job.id).update(status=DraftStatus.FAILED, error=str(exc)[:500], finished_at=timezone.now())
            return {"success": False, "message": "Drafting failed.", "error_code": "SERVICE_UNAVAILABLE"}
        except Exception as exc:  # noqa: BLE001
            logger.exception("AI draft job %s raised", job.id)
            AIDraftJob.objects.filter(id=job.id).update(status=DraftStatus.FAILED, error=str(exc)[:500], finished_at=timezone.now())
            return {"success": False, "message": "Drafting failed.", "error_code": "INTERNAL_ERROR"}

        # "NONE" is the guardrail's escape hatch: the facts support nothing for this
        # section, so the honest draft is no draft (rule 3 — omit absent topics).
        text = "" if text.strip().upper() == "NONE" else text
        AIDraftJob.objects.filter(id=job.id).update(status=DraftStatus.DONE, draft_text=text, finished_at=timezone.now(), error="")
        job.refresh_from_db()
        return {"success": True, "message": "Draft ready.", "data": AIGatewayService.job_dict(job)}

    # -- vision extraction (Tier B, SAD §13) -------------------------------- #
    @staticmethod
    def extract_table(
        requester: Any,
        *,
        permission: str,
        subject_id: Any,
        media_id: Any,
        contract: dict,
        surface: str = JobSurface.ATTENDANCE_SHEET,
        ip=None,
    ) -> dict:
        """Queue one strict-JSON table transcription of a photographed form.

        Generic by construction: the gateway is handed an image and a **column
        contract**, and that is all it ever learns. It does not know the sheet records
        attendance, cannot tell a name from a phone number, and holds no rule about
        what a valid cell looks like — every one of those lives in the calling module,
        where the deterministic validators that bracket the model live too (P-ADR-007).

        What comes back is a job, not a table. The gateway records the transcription on
        the row and the caller collects it, exactly as with a draft: a transcription is
        a suggestion until a human has been through the sheet.
        """
        capabilities = AIGatewayService.capability_map()
        if not capabilities["vision"]:
            return {"success": False, "message": "AI table extraction is not enabled on this instance.", "error_code": "SERVICE_UNAVAILABLE"}
        auth = authorize(requester, permission)
        if not auth["success"]:
            return auth
        if not media_id:
            return {"success": False, "message": "An uploaded image is required.", "error_code": "VALIDATION_ERROR"}

        payload = prompts.build_extraction_prompt(contract=contract)
        job = AIDraftJob.objects.create(
            surface=surface,
            subject_id=subject_id,
            section="table",
            status=DraftStatus.PENDING,
            model_tag=vision_model_tag(),
            prompt_version=payload["prompt_version"],
            input_media_id=media_id,
            system_prompt=payload["system"],
            prompt=payload["prompt"],
            # The contract is stored with the job, not re-read at collection time: a
            # transcription's columns must keep meaning what they meant when it ran.
            notes={"contract": contract},
            created_by=requester if getattr(requester, "pk", None) else None,
        )
        AuditService.record(
            actor=requester,
            verb=AuditVerb.CREATE,
            entity_type=_ENTITY,
            entity_id=job.id,
            metadata={
                "surface": surface,
                "subject": str(subject_id),
                "section": job.section,
                "model_tag": job.model_tag,
                "prompt_version": job.prompt_version,
                "media": str(media_id),
            },
            ip=ip,
        )
        AIGatewayService._enqueue_extraction(job)
        job.refresh_from_db()
        return {"success": True, "message": "Extraction queued.", "http_status": 202, "data": AIGatewayService.job_dict(job)}

    @staticmethod
    def _enqueue_extraction(job: AIDraftJob) -> None:
        from .tasks import run_extract_job

        try:
            run_extract_job.delay(str(job.id))
        except Exception:  # noqa: BLE001 — no broker: extract now rather than leave it queued forever
            logger.warning("Could not enqueue AI extraction job %s; extracting inline", job.id)
            AIGatewayService.run_extract_job(job.id)

    @staticmethod
    def run_extract_job(job_id: Any, client=None) -> dict:
        """Task entry point: preprocess the image, call the VLM, record the outcome.

        Never raises, for the same reason drafting never does — a failed extraction is
        a state the reviewer retries, not a traceback in a worker log. A model that
        answers with prose or truncated JSON lands here as `FAILED` with the reason.
        """
        job = AIDraftJob.objects.filter(id=job_id).first()
        if not job:
            return {"success": False, "message": "Extraction job not found.", "error_code": "NOT_FOUND"}
        if job.status in (DraftStatus.DONE, DraftStatus.FAILED):
            return {"success": True, "message": "Extraction job already finished.", "data": AIGatewayService.job_dict(job)}

        AIDraftJob.objects.filter(id=job.id).update(status=DraftStatus.RUNNING, started_at=timezone.now(), error="")
        image = AIGatewayService._image_bytes(job.input_media_id)
        if image is None:
            return AIGatewayService._fail_extraction(job, "The uploaded image could not be read from storage.", "NOT_FOUND")

        from . import vision  # local: keeps Pillow/OpenCV off the import path of instances without the tier

        prepared, notes = vision.preprocess(image)
        try:
            raw, usage = (client or build_vision_client()).extract_json(
                system=job.system_prompt,
                prompt=job.prompt,
                images=[prepared],
                max_tokens=int(getattr(settings, "AI_EXTRACT_MAX_TOKENS", 4096)),
                context_tokens=int(getattr(settings, "AI_EXTRACT_CONTEXT_TOKENS", 12288)),
            )
        except InferenceError as exc:
            logger.warning("AI extraction job %s failed: %s", job.id, exc)
            return AIGatewayService._fail_extraction(job, str(exc), "SERVICE_UNAVAILABLE", notes=notes)
        except Exception as exc:  # noqa: BLE001
            logger.exception("AI extraction job %s raised", job.id)
            return AIGatewayService._fail_extraction(job, str(exc), "INTERNAL_ERROR", notes=notes)

        contract = (job.notes or {}).get("contract") or {}
        result = tables.normalize(contract, raw)
        # A run that *fits* but only just is the next failure waiting for a longer sheet, so
        # say so once here rather than discovering it on the sheet that overflows.
        if usage.get("headroom_tokens", 0) < 0.15 * usage.get("context_tokens", 1):
            logger.warning(
                "AI extraction job %s left only %s tokens of a %s-token window (%s rows). Consider raising AI_EXTRACT_CONTEXT_TOKENS.",
                job.id,
                usage["headroom_tokens"],
                usage["context_tokens"],
                len(result["rows"]),
            )
        AIDraftJob.objects.filter(id=job.id).update(
            status=DraftStatus.DONE,
            # Verbatim, so "what did the model actually say" survives normalization.
            draft_text=json.dumps(raw, sort_keys=True, default=str)[:200_000],
            result=result,
            notes={**(job.notes or {}), "preprocessing": notes, "rows": len(result["rows"]), "usage": usage},
            finished_at=timezone.now(),
            error="",
        )
        job.refresh_from_db()
        return {"success": True, "message": "Extraction ready.", "data": AIGatewayService.job_dict(job)}

    @staticmethod
    def _image_bytes(media_id: Any):
        """The photograph, via media_svc's service — the gateway never touches a bucket."""
        if not media_id:
            return None
        from media_svc.services import MediaService

        return MediaService.read_bytes(media_id)

    @staticmethod
    def _fail_extraction(job: AIDraftJob, error: str, error_code: str, notes: dict = None) -> dict:
        AIDraftJob.objects.filter(id=job.id).update(
            status=DraftStatus.FAILED,
            error=str(error)[:500],
            notes={**(job.notes or {}), **({"preprocessing": notes} if notes else {})},
            finished_at=timezone.now(),
        )
        return {"success": False, "message": "Extraction failed.", "error_code": error_code}

    # -- collection --------------------------------------------------------- #
    @staticmethod
    def jobs(requester: Any, *, permission: str, job_ids: Iterable[Any]) -> dict:
        """Fetch jobs by id so the calling surface can collect finished drafts (see
        the module docstring — the gateway cannot write one anywhere itself)."""
        auth = authorize(requester, permission)
        if not auth["success"]:
            return auth
        ids = [str(job_id) for job_id in job_ids if job_id]
        found = AIDraftJob.objects.filter(id__in=ids) if ids else AIDraftJob.objects.none()
        return {"success": True, "message": "Draft jobs.", "data": {"jobs": [AIGatewayService.job_dict(job) for job in found]}}

    @staticmethod
    def job_dict(job: AIDraftJob, *, include_text: bool = True) -> dict:
        data = {
            "id": str(job.id),
            "surface": job.surface,
            "subject_id": str(job.subject_id),
            "section": job.section,
            "status": job.status,
            "model_tag": job.model_tag,
            "prompt_version": job.prompt_version,
            "facts_version": job.facts_version,
            "error": job.error,
            "started_at": job.started_at.isoformat() if job.started_at else None,
            "finished_at": job.finished_at.isoformat() if job.finished_at else None,
        }
        if include_text:
            data["draft_text"] = job.draft_text
        if job.surface == JobSurface.ATTENDANCE_SHEET:
            # A vision job's payload is the table, how the image was prepared, and what the
            # run cost in tokens; the stored contract is not echoed — the caller wrote it.
            # Keyed on the vision surface itself, not "anything but report": the
            # enhancement surface is a text job and must read like one.
            data["result"] = job.result or {}
            data["preprocessing"] = (job.notes or {}).get("preprocessing") or {}
            data["usage"] = (job.notes or {}).get("usage") or {}
        return data


def capabilities() -> dict:
    """Module-level shorthand for services that only need to branch on the tier."""
    return AIGatewayService.capability_map()


def draft_enabled() -> bool:
    return bool(capabilities()["drafting"])


def table_contract(*, columns: list, header_fields: list = None, row_label: str = "row") -> dict:
    """Build an extraction contract (`tables.build_contract`) through the service
    layer, so a caller never imports the gateway's internals to describe its own
    columns — the module's public interface stays `services.py` + `enums.py`."""
    return tables.build_contract(columns=columns, header_fields=header_fields or [], row_label=row_label)


def vision_enabled() -> bool:
    """Whether the paper path exists on this instance (W-MON04-110). Callers gate a
    whole affordance on this, so it answers from configuration alone — a sidecar that
    is down is a reachability problem, not a missing feature."""
    return bool(capabilities()["vision"])
