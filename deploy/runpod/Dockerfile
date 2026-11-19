# The inference runtime for a *rented* GPU — Ollama with a token-checking reverse proxy in
# front of it. Built once, pushed to a registry, run as a RunPod template.
# Full guide: docs/deployment.md §7, "Renting the GPU: Ollama on RunPod".
#
# Why a proxy at all: Ollama has no authentication, and a RunPod pod's HTTP port is a
# public URL. Without the proxy anyone who guessed the pod id could run prompts on your
# card — and, far worse, the link carries photographs of attendance and payment sheets.
# Caddy answers 401 to anything that does not present `Authorization: Bearer <token>`,
# and Ollama itself is bound to 127.0.0.1, unreachable from outside the container.
#
# Same Ollama pin as docker-compose.prod.yml — keep them in step: the VLM has a floor
# ("requires a newer version of Ollama") and provenance names the runtime that ran.
FROM caddy:2 AS caddy

FROM ollama/ollama:0.32.4

COPY --from=caddy /usr/bin/caddy /usr/local/bin/caddy
COPY entrypoint.sh /usr/local/bin/commr-runtime
RUN chmod +x /usr/local/bin/commr-runtime

# Bind Ollama to loopback — only Caddy talks to it. Models live under /workspace so a
# RunPod network volume mounted there survives the pod being stopped or recreated;
# without it every start re-downloads ~11 GB. KEEP_ALIVE=-1: the card is rented and
# dedicated, so never unload — a cold weight load on the first request of the day is
# the one thing that can push a first byte past the hosting proxy's 100 s limit.
ENV OLLAMA_HOST=127.0.0.1:11434 \
    OLLAMA_MODELS=/workspace/ollama \
    OLLAMA_KEEP_ALIVE=-1 \
    AI_TIER=b \
    AI_TEXT_MODEL=qwen2.5:7b-instruct-q4_K_M \
    AI_VISION_MODEL=qwen2.5vl:7b \
    PROXY_PORT=8080

EXPOSE 8080
ENTRYPOINT ["/usr/local/bin/commr-runtime"]
