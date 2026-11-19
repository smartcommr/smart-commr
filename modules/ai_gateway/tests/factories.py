"""Test doubles for the inference server.

CI must never require a GPU or a model download (phase-22 decisions log), so every
automated test drives a stub. The live-model run is a manual acceptance item.
"""

import io


def sheet_image_bytes(size=(1200, 1600)) -> bytes:
    """A real (blank) JPEG standing in for a photographed sheet.

    Real bytes rather than a sentinel: the extraction job preprocesses its input before
    the model sees it, and a fake byte string would skip that step and quietly stop
    testing it (SAD §13 preprocessing).
    """
    from PIL import Image

    buffer = io.BytesIO()
    Image.new("RGB", size, "white").save(buffer, format="JPEG")
    return buffer.getvalue()


class StubClient:
    """Stands in for `OllamaClient`. Records what it was asked, returns what it was
    told to — which is what makes the guardrail assertion possible: the test can
    inspect the exact payload that would have reached a model."""

    def __init__(self, response: str = "The team visited households this week.", *, available: bool = True, raises: Exception = None):
        self.response = response
        self._available = available
        self.raises = raises
        self.calls: list[dict] = []

    def available(self) -> bool:
        return self._available

    def generate(self, *, system: str, prompt: str, max_tokens: int = 800) -> str:
        self.calls.append({"system": system, "prompt": prompt, "max_tokens": max_tokens})
        if self.raises:
            raise self.raises
        return self.response

    @property
    def last(self) -> dict:
        return self.calls[-1]


class StubVisionClient(StubClient):
    """Stands in for the VLM. Returns a pre-authored extraction payload and records
    the payload it was handed, so a test can assert what reached the model — the
    Tier-B guardrail is "an image and a column contract, nothing else", and that is
    only checkable by looking at the call (SAD §13.2)."""

    def __init__(self, payload: dict = None, *, available: bool = True, raises: Exception = None):
        super().__init__(available=available, raises=raises)
        self.payload = payload if payload is not None else {"header": {}, "rows": []}

    def extract_json(self, *, system: str, prompt: str, images, max_tokens: int = 4096, context_tokens: int = 12288):
        self.calls.append({"system": system, "prompt": prompt, "images": list(images), "max_tokens": max_tokens, "context_tokens": context_tokens})
        if self.raises:
            raise self.raises
        # `usage` mirrors what Ollama reports, so the caller's accounting is exercised too.
        prompt_tokens, answer_tokens = 1400, 900
        usage = {
            "prompt_tokens": prompt_tokens,
            "answer_tokens": answer_tokens,
            "context_tokens": context_tokens,
            "max_answer_tokens": max_tokens,
            "done_reason": "stop",
            "seconds": 0.0,
            "headroom_tokens": max(context_tokens - prompt_tokens - answer_tokens, 0),
        }
        return self.payload, usage
