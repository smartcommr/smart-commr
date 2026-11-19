"""
Where the inference runtime lives must stay an operator's decision (P-ADR-006).

`AI_OLLAMA_URL` is the whole docker-vs-bare-metal switch: the sidecar, a runtime on the
host, or a shared GPU box. Three topologies, one setting, read from `envs/.env` like
every other setting the services take.

**This file exists because getting that wrong is silent.** The compose files used to set
`AI_OLLAMA_URL` in their `environment:` block, and `environment:` beats `env_file:` — so
an operator who set it in `envs/.env` saw it ignored with no warning at all. The first
attempt at a fix rewrote it as `${AI_OLLAMA_URL:-http://ollama:11434}`, which *looks*
right and changes nothing: compose substitutes from the shell and a root `.env`, never
from the files in its own `env_file:` list, and this repo has no root `.env`. It took
rendering `docker compose config` to notice that two of three services were still
pinned to the sidecar.

So the assertion is made against the compose files themselves rather than against any
Python behaviour, because that is where the mistake can be made again.
"""

import pathlib
import re

import pytest

REPO = pathlib.Path(__file__).resolve().parents[3]
COMPOSE = ["docker-compose.dev.yml", "docker-compose.prod.yml"]

# Services that talk to the inference runtime. `scheduler` is included because it loads
# the same env and a future task could.
AI_SERVICES = ("web", "worker", "scheduler")


def _service_blocks(text: str) -> dict[str, str]:
    """Crude top-level service split — enough to attribute a line to a service, and
    deliberately not a YAML parse: the point is to read the file as a person does,
    including the parts a parser would discard."""
    blocks: dict[str, str] = {}
    name = None
    for line in text.splitlines():
        match = re.match(r"^  ([a-z0-9_-]+):\s*$", line)
        if match:
            name = match.group(1)
            blocks[name] = ""
        elif name is not None:
            blocks[name] += line + "\n"
    return blocks


@pytest.mark.parametrize("filename", COMPOSE)
def test_no_compose_service_pins_the_inference_url(filename):
    """The regression. A service that sets `AI_OLLAMA_URL` — literally or through a
    `${...}` substitution — overrides `envs/.env` and takes the choice away from the
    operator."""
    text = (REPO / filename).read_text()
    offenders = []
    for service, body in _service_blocks(text).items():
        for line in body.splitlines():
            stripped = line.strip()
            if stripped.startswith("#"):
                continue
            if re.match(r"^AI_OLLAMA_URL\s*[:=]", stripped):
                offenders.append(f"{filename}:{service} -> {stripped}")

    assert not offenders, (
        "These services pin AI_OLLAMA_URL and so ignore envs/.env:\n  "
        + "\n  ".join(offenders)
        + "\n\nRemove the line and let `env_file: envs/.env` supply it. A "
        "`${AI_OLLAMA_URL:-...}` default does NOT fix this — compose substitutes from "
        "the shell and a root .env, not from env_file."
    )


@pytest.mark.parametrize("filename", COMPOSE)
def test_the_services_that_need_the_runtime_load_the_env_file(filename):
    """Having removed the override, `env_file:` is the only thing supplying the URL — so
    a service that lost it would silently fall back to the Django default (localhost),
    which inside a container is the container itself."""
    blocks = _service_blocks((REPO / filename).read_text())
    for service in AI_SERVICES:
        assert service in blocks, f"{filename} has no `{service}` service"
        assert "envs/.env" in blocks[service], f"{filename}:{service} must load envs/.env"


@pytest.mark.parametrize("filename", COMPOSE)
def test_containers_can_reach_a_runtime_on_the_host(filename):
    """`host.docker.internal` is the host topology, and the **only** way to use an Apple
    Silicon GPU — Docker cannot pass Metal into a Linux container.

    Docker Desktop provides the name; plain Linux does not, which is exactly where a
    cloud VM lands. Without the explicit mapping the host topology works on a laptop and
    fails on the server, which is the worst shape a deployment option can have.
    """
    blocks = _service_blocks((REPO / filename).read_text())
    for service in AI_SERVICES:
        assert "host.docker.internal:host-gateway" in blocks[service], (
            f"{filename}:{service} needs `extra_hosts: - \"host.docker.internal:host-gateway\"` "
            "so a runtime on the host is reachable on Linux too"
        )


def test_the_sidecar_stays_opt_in():
    """The sidecar is behind the `ai` profile in both files, so an instance that points
    at an external runtime — or runs `AI_TIER=none` — never starts a 6 GB container it
    has no use for."""
    for filename in COMPOSE:
        blocks = _service_blocks((REPO / filename).read_text())
        for service in ("ollama", "ollama-init"):
            assert service in blocks, f"{filename} has no `{service}` service"
            assert 'profiles: ["ai"]' in blocks[service], f"{filename}:{service} must stay behind the ai profile"


def test_the_example_env_ships_a_url_that_works_in_a_container():
    """A fresh clone copies `.env.example` and starts the sidecar. `127.0.0.1` there
    would point the container at itself — the kind of default that looks like a broken
    feature rather than a misconfiguration."""
    text = (REPO / "envs" / ".env.example").read_text()
    setting = next(line for line in text.splitlines() if line.startswith("AI_OLLAMA_URL="))
    assert setting == "AI_OLLAMA_URL=http://ollama:11434", setting


def test_the_gpu_overlay_exists_and_only_touches_the_sidecar():
    """A GPU is a device request, not a URL: it fails outright on a host without the
    NVIDIA container runtime, so it cannot live in the default file. It is the one
    overlay, and it must not quietly redefine anything else."""
    overlay = REPO / "docker-compose.ai-gpu.yml"
    assert overlay.exists(), "docker-compose.ai-gpu.yml is the documented GPU path"
    blocks = _service_blocks(overlay.read_text())
    assert set(blocks) == {"ollama"}, f"the overlay should touch only the sidecar, got {sorted(blocks)}"
    assert "capabilities: [gpu]" in blocks["ollama"]
