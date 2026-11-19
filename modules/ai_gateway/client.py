"""
Ollama HTTP client — the only code in the platform that opens a socket to a model.

Deliberately stdlib-only (`urllib`): the AI tier is optional, and an optional tier
must not add a mandatory dependency to `requirements.txt` for the instances that
never enable it.

The runtime is normally on a private address (`http://ollama:11434` inside the
compose network, `127.0.0.1` on a single host), and there is nothing to authenticate
to: local-only inference is the sovereignty guarantee (P-ADR-006), not a deployment
detail. The one exception is a *rented* GPU (`docs/deployment.md` §7, "Renting the
GPU"): the runtime then sits behind a reverse proxy on the public internet, and
`AI_OLLAMA_AUTH_TOKEN` is the bearer token that proxy demands. Ollama itself has no
authentication, so the token is checked by the proxy in front of it, never by Ollama —
which is why it is optional here and blank everywhere the runtime is private.

Every completion is **streamed** and re-assembled here. Not for a typing effect —
nothing in the platform renders tokens as they arrive — but because a proxy between
the worker and the runtime (RunPod's, Cloudflare's, most corporate ones) closes a
connection that has produced no byte for ~100 seconds, and a non-streamed vision read of
a dense sheet sits silent for longer than that. A stream's first chunk arrives as soon
as the prompt is evaluated and then never goes quiet. Callers still see one body.
"""

import base64
import json
import logging
import urllib.error
import urllib.request
from typing import Optional, Sequence


def _text_context_tokens() -> int:
    """The text model's window (`AI_TEXT_CONTEXT_TOKENS`, W-REP-011)."""
    from django.conf import settings

    return int(getattr(settings, "AI_TEXT_CONTEXT_TOKENS", 8192))


logger = logging.getLogger(__name__)

_AVAILABILITY_TIMEOUT_SECONDS = 3

# Sent on every request — see `_headers`.
_USER_AGENT = "smart-commr-ai-gateway/1.0"


class InferenceError(RuntimeError):
    """The model could not be reached, or did not return usable text."""


class OllamaClient:
    def __init__(self, base_url: str, model_tag: str, timeout: int = 600, auth_token: str = ""):
        self.base_url = (base_url or "").rstrip("/")
        self.model_tag = model_tag
        # With a streamed body this is an *inactivity* timeout — the longest the runtime
        # may go without producing a chunk — rather than a ceiling on the whole answer.
        self.timeout = timeout
        self.auth_token = (auth_token or "").strip()

    def _headers(self, **extra: str) -> dict:
        headers = dict(extra)
        # Name ourselves. urllib's default is `Python-urllib/3.x`, and a hosting proxy
        # in front of a rented GPU may ban that signature outright: RunPod is
        # Cloudflare-fronted and answers it with a 403 and `error code: 1010`, before
        # the request reaches the pod at all. It arrives looking exactly like a
        # rejected token, and no amount of checking the token explains it. Any honest
        # identifier passes; the private topologies never cared either way.
        headers.setdefault("User-Agent", _USER_AGENT)
        if self.auth_token:
            headers["Authorization"] = f"Bearer {self.auth_token}"
        return headers

    # -- probing ------------------------------------------------------------ #
    def available(self) -> bool:
        """Is the sidecar up and holding the pinned tag?

        Both halves matter: a running Ollama with the model not yet pulled would
        otherwise advertise a capability that fails minutes later inside a job.
        """
        try:
            body = self._get("/api/tags", timeout=_AVAILABILITY_TIMEOUT_SECONDS)
        except InferenceError:
            return False
        tags = {str(m.get("name") or "") for m in (body.get("models") or [])}
        # Ollama reports an untagged pull as `name:latest`; accept either spelling.
        return self.model_tag in tags or f"{self.model_tag}:latest" in tags

    # -- generation --------------------------------------------------------- #
    def generate(self, *, system: str, prompt: str, max_tokens: int = 800) -> str:
        """One non-streamed completion. Raises InferenceError on anything else.

        `temperature` is low and fixed: this is grounded extraction-and-phrasing,
        not creative writing, and a wandering model produces numerals the post-check
        then has to catch.
        """
        payload = {
            "model": self.model_tag,
            "system": system,
            "prompt": prompt,
            "stream": True,
            # `num_ctx` is not optional here either (see `extract_json`): Ollama's default
            # window is small, and a synthesis over forty field reports would otherwise
            # have its FACTS silently truncated from the head — the guardrails first.
            "options": {"temperature": 0.2, "top_p": 0.9, "num_predict": max_tokens, "num_ctx": _text_context_tokens()},
        }
        body = self._post("/api/generate", payload)
        text = str(body.get("response") or "").strip()
        if not text:
            raise InferenceError("The model returned an empty response.")
        return text

    def extract_json(self, *, system: str, prompt: str, images: Sequence[bytes], max_tokens: int = 2048, context_tokens: int = 12288) -> tuple[dict, dict]:
        """One vision completion constrained to JSON (Tier B, SAD §13.2).

        Three constraints do the work, and they are the prototype's, not new ones:
        `format: "json"` makes the runtime reject non-JSON tokens, temperature 0.1
        stops the drift that turns a transcription into a paraphrase, and the images
        ride as base64 in the same request the prompt does.

        `num_ctx` is the fourth, and it is not optional here. Ollama's default window is
        4096 tokens for *everything* — image, prompt and answer share it — and a
        photographed page is worth a couple of thousand before the model writes a
        character. Ask for a 4096-token answer inside a 4096-token window and it stops
        mid-object; the JSON will not parse. The window costs RAM (KV cache), which is why
        it is a setting rather than a constant.

        Returns `(parsed, usage)`. **Truncation is detected, not inferred**: Ollama reports
        `done_reason` and the token counts, so "the answer was cut off" is a fact this
        raises with the numbers attached, rather than a JSON parse error an operator has to
        reverse-engineer. `usage` is recorded on the job so the window can be sized from
        evidence — the alternative is picking a number and hoping, which is how the 4096
        default went unnoticed in the first place.
        """
        payload = {
            "model": self.model_tag,
            "system": system,
            "prompt": prompt,
            "images": [base64.b64encode(image).decode("ascii") for image in images],
            "stream": True,
            "format": "json",
            "options": {"temperature": 0.1, "top_p": 0.9, "num_predict": max_tokens, "num_ctx": context_tokens},
        }
        body = self._post("/api/generate", payload)
        text = str(body.get("response") or "").strip()
        usage = {
            "prompt_tokens": int(body.get("prompt_eval_count") or 0),  # image + prompt
            "answer_tokens": int(body.get("eval_count") or 0),
            "context_tokens": context_tokens,
            "max_answer_tokens": max_tokens,
            "done_reason": str(body.get("done_reason") or ""),
            "seconds": round(int(body.get("total_duration") or 0) / 1e9, 1),
        }
        usage["headroom_tokens"] = max(context_tokens - usage["prompt_tokens"] - usage["answer_tokens"], 0)
        if not text:
            raise InferenceError("The model returned an empty response.")

        # `done_reason == "length"` is the runtime telling us it stopped because it ran out
        # of room, not because the sheet ended. That is a *configuration* fault with an
        # obvious remedy, and it deserves to be reported as one — the alternative is the
        # generic JSON error below, which sends an operator looking at the model.
        if usage["done_reason"] == "length":
            raise InferenceError(
                f"The answer was cut off after {usage['answer_tokens']} tokens "
                f"(image + prompt used {usage['prompt_tokens']} of a {context_tokens}-token window). "
                f"Raise AI_EXTRACT_CONTEXT_TOKENS (and AI_EXTRACT_MAX_TOKENS if it is the smaller limit), "
                f"or photograph fewer rows per sheet."
            )
        try:
            parsed = json.loads(text)
        except json.JSONDecodeError as exc:
            # Say *how* it was invalid: a response that merely stopped mid-object is
            # indistinguishable from "the model is bad" unless the length and the tail are
            # in the message the reviewer and the log actually see.
            raise InferenceError(f"The model did not return valid JSON ({len(text)} chars, ends: …{text[-60:]!r}).") from exc
        if not isinstance(parsed, dict):
            raise InferenceError("The model returned JSON that is not an object.")
        return parsed, usage

    # -- transport ---------------------------------------------------------- #
    def _get(self, path: str, timeout: Optional[int] = None) -> dict:
        request = urllib.request.Request(f"{self.base_url}{path}", headers=self._headers(), method="GET")
        return self._request(request, timeout or self.timeout)

    def _post(self, path: str, payload: dict) -> dict:
        """POST and return **one** body, whether the runtime streamed it or not.

        Ollama streams as newline-delimited JSON: one object per chunk carrying a piece
        of `response`, and a final object with `done: true` and the counters. This joins
        the pieces and returns the final object with the full text in `response`, so
        `generate`/`extract_json` read exactly the shape a non-streamed call would have
        given them. A single-object body (a runtime ignoring `stream`) is the degenerate
        one-line case of the same loop.
        """
        request = urllib.request.Request(
            f"{self.base_url}{path}",
            data=json.dumps(payload).encode("utf-8"),
            headers=self._headers(**{"Content-Type": "application/json"}),
            method="POST",
        )
        return self._request(request, self.timeout)

    def _request(self, request, timeout: int) -> dict:
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310 — private, operator-configured URL
                return self._read_body(response)
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", "replace")[:200] if hasattr(exc, "read") else ""
            if exc.code in (401, 403):
                if self.auth_token:
                    hint = " The runtime's proxy refused the credentials — check AI_OLLAMA_AUTH_TOKEN on both ends."
                else:
                    hint = " The runtime demands a token and AI_OLLAMA_AUTH_TOKEN is not set."
                detail = (detail + hint).strip()
            raise InferenceError(f"Inference server returned {exc.code}. {detail}".strip()) from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise InferenceError(f"Could not reach the inference server at {self.base_url}: {exc}") from exc
        except json.JSONDecodeError as exc:
            raise InferenceError("Inference server returned a malformed response.") from exc

    @staticmethod
    def _read_body(response) -> dict:
        """Join an NDJSON stream into the final object; pass a plain object through."""
        merged: dict = {}
        pieces: list[str] = []
        saw_line = False
        for raw in response:
            line = raw.decode("utf-8").strip()
            if not line:
                continue
            saw_line = True
            chunk = json.loads(line)
            if not isinstance(chunk, dict):
                raise InferenceError("Inference server returned a malformed response.")
            pieces.append(str(chunk.get("response") or ""))
            merged = chunk
        if not saw_line:
            return {}
        merged["response"] = "".join(pieces)
        return merged
