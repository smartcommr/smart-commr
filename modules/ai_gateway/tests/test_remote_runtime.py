"""
The runtime on a *rented* GPU (deployment.md §7, "Renting the GPU").

Two things have to hold for `AI_OLLAMA_URL=https://<pod>-8080.proxy.runpod.net` to
work, and neither is visible from the sidecar topology where everything is private:

1. the client must present `AI_OLLAMA_AUTH_TOKEN` as a bearer token, because Ollama has
   no authentication of its own and the proxy in front of it is the only gate between
   the public internet and photographs of attendance sheets;
2. every completion must **stream**, because the hosting proxy closes a connection that
   has produced no byte for ~100 seconds, and a non-streamed vision read sits silent for
   longer than that. Callers must still see one body.
"""

import io
import json
import urllib.error

import pytest

from ai_gateway.client import InferenceError, OllamaClient


class _FakeResponse(io.BytesIO):
    """`urlopen`'s return value: a context manager you can iterate line by line."""

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
        return False


def _capture(monkeypatch, body: bytes, status: int = 200):
    """Route `urlopen` to a canned body and hand back the requests it saw."""
    seen = []

    def fake_urlopen(request, timeout=None):
        seen.append(request)
        if status != 200:
            raise urllib.error.HTTPError(request.full_url, status, "nope", hdrs=None, fp=io.BytesIO(b"unauthorized"))
        return _FakeResponse(body)

    monkeypatch.setattr("ai_gateway.client.urllib.request.urlopen", fake_urlopen)
    return seen


def _ndjson(*chunks: dict) -> bytes:
    return "".join(json.dumps(chunk) + "\n" for chunk in chunks).encode("utf-8")


# -- the token ---------------------------------------------------------------- #
def test_a_configured_token_rides_as_a_bearer_header_on_every_request(monkeypatch):
    seen = _capture(monkeypatch, _ndjson({"models": [{"name": "m:7b"}]}))
    client = OllamaClient(base_url="https://pod-8080.proxy.runpod.net", model_tag="m:7b", auth_token="s3cret")

    assert client.available() is True
    assert seen[0].get_header("Authorization") == "Bearer s3cret"


def test_the_post_path_carries_the_same_header(monkeypatch):
    seen = _capture(monkeypatch, _ndjson({"response": "hi", "done": True}))
    client = OllamaClient(base_url="https://pod-8080.proxy.runpod.net", model_tag="m:7b", auth_token="s3cret")

    assert client.generate(system="s", prompt="p") == "hi"
    assert seen[0].get_header("Authorization") == "Bearer s3cret"
    assert seen[0].get_header("Content-type") == "application/json"


def test_every_request_names_the_client_rather_than_urllib(monkeypatch):
    """urllib's default `Python-urllib/3.x` is a banned signature behind Cloudflare —
    RunPod answers it 403 `error code: 1010` before the pod sees it, which reads as a
    rejected token. Both verbs must carry a real User-Agent."""
    seen = _capture(monkeypatch, _ndjson({"models": [{"name": "m:7b"}]}))
    client = OllamaClient(base_url="https://pod-8080.proxy.runpod.net", model_tag="m:7b", auth_token="s3cret")
    client.available()

    seen_post = _capture(monkeypatch, _ndjson({"response": "hi", "done": True}))
    client.generate(system="s", prompt="p")

    for request in (*seen, *seen_post):
        agent = request.get_header("User-agent")
        assert agent and "urllib" not in agent.lower()


def test_no_token_means_no_header_at_all(monkeypatch):
    """The private topologies stay exactly as they were: a sidecar that suddenly saw an
    `Authorization: Bearer` header would be a change nobody asked for."""
    seen = _capture(monkeypatch, _ndjson({"models": []}))
    client = OllamaClient(base_url="http://ollama:11434", model_tag="m:7b")

    client.available()
    assert seen[0].get_header("Authorization") is None


def test_a_refused_token_names_the_setting_to_check(monkeypatch):
    """A 401 from the pod is a paired-setting mismatch, not a model fault — say so."""
    _capture(monkeypatch, b"", status=401)
    client = OllamaClient(base_url="https://pod-8080.proxy.runpod.net", model_tag="m:7b", auth_token="wrong")

    with pytest.raises(InferenceError) as raised:
        client.generate(system="s", prompt="p")
    assert "401" in str(raised.value)
    assert "AI_OLLAMA_AUTH_TOKEN" in str(raised.value)


def test_a_missing_token_against_a_gated_runtime_says_which_side_is_blank(monkeypatch):
    _capture(monkeypatch, b"", status=401)
    client = OllamaClient(base_url="https://pod-8080.proxy.runpod.net", model_tag="m:7b")

    with pytest.raises(InferenceError) as raised:
        client.generate(system="s", prompt="p")
    assert "AI_OLLAMA_AUTH_TOKEN is not set" in str(raised.value)


# -- streaming ---------------------------------------------------------------- #
def test_completions_are_requested_as_a_stream(monkeypatch):
    """The proxy's ~100 s first-byte limit is the reason; `stream: true` is the fix."""
    seen = _capture(monkeypatch, _ndjson({"response": "x", "done": True}))
    client = OllamaClient(base_url="http://ollama:11434", model_tag="m:7b")

    client.generate(system="s", prompt="p")
    assert json.loads(seen[0].data)["stream"] is True

    seen = _capture(monkeypatch, _ndjson({"response": "{}", "done": True, "done_reason": "stop"}))
    client.extract_json(system="s", prompt="p", images=[b"jpg"])
    assert json.loads(seen[0].data)["stream"] is True


def test_streamed_chunks_are_joined_into_the_one_body_callers_expect(monkeypatch):
    """Text is the concatenation of every chunk; the counters come from the final one,
    which is the only chunk Ollama puts them on."""
    _capture(
        monkeypatch,
        _ndjson(
            {"response": '{"rows": [', "done": False},
            {"response": '{"a": 1}', "done": False},
            {"response": "]}", "done": True, "done_reason": "stop", "prompt_eval_count": 3411, "eval_count": 245, "total_duration": 42_000_000_000},
        ),
    )
    client = OllamaClient(base_url="http://ollama:11434", model_tag="vlm:7b")

    parsed, usage = client.extract_json(system="s", prompt="p", images=[b"jpg"], max_tokens=4096, context_tokens=12288)

    assert parsed == {"rows": [{"a": 1}]}
    assert usage["prompt_tokens"] == 3411
    assert usage["answer_tokens"] == 245
    assert usage["seconds"] == 42.0
    assert usage["done_reason"] == "stop"


def test_a_runtime_that_answers_in_one_object_still_works(monkeypatch):
    """`stream` ignored by an older or fronted runtime is the one-line case of the same
    loop — not a separate code path to keep alive."""
    _capture(monkeypatch, json.dumps({"response": "whole answer", "done": True}).encode("utf-8"))
    client = OllamaClient(base_url="http://ollama:11434", model_tag="m:7b")

    assert client.generate(system="s", prompt="p") == "whole answer"


def test_a_truncated_stream_is_still_reported_as_a_window_fault(monkeypatch):
    """The `done_reason: length` diagnosis (test_table_extraction) must survive the
    transport change — it reads the final chunk, which is exactly where Ollama puts it."""
    _capture(monkeypatch, _ndjson({"response": '{"rows": [', "done": False}, {"response": "", "done": True, "done_reason": "length", "prompt_eval_count": 1800, "eval_count": 4096}))
    client = OllamaClient(base_url="http://ollama:11434", model_tag="vlm:7b")

    with pytest.raises(InferenceError) as raised:
        client.extract_json(system="s", prompt="p", images=[b"jpg"], max_tokens=4096, context_tokens=4096)
    assert "cut off after 4096 tokens" in str(raised.value)


# -- the settings seam -------------------------------------------------------- #
def test_the_built_clients_read_the_token_from_settings(settings):
    from ai_gateway.services import build_client, build_vision_client

    settings.AI_OLLAMA_AUTH_TOKEN = "from-settings"
    assert build_client().auth_token == "from-settings"
    assert build_vision_client().auth_token == "from-settings"

    settings.AI_OLLAMA_AUTH_TOKEN = ""
    assert build_client().auth_token == ""


def test_the_example_env_ships_the_token_blank():
    """Every private topology must keep working with a copied `.env.example`."""
    import pathlib

    text = (pathlib.Path(__file__).resolve().parents[3] / "envs" / ".env.example").read_text()
    assert "AI_OLLAMA_AUTH_TOKEN=\n" in text
