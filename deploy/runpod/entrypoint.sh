#!/bin/sh
# Start Ollama on loopback, pull the pinned models into the persistent volume, then put
# a bearer-token-checking Caddy in front on $PROXY_PORT. Exits if either process dies,
# so the pod shows as unhealthy instead of serving 502s forever.
set -eu

: "${AI_OLLAMA_AUTH_TOKEN:?Set AI_OLLAMA_AUTH_TOKEN on the pod (generate one with: openssl rand -hex 32). Refusing to start an open inference server.}"
: "${AI_TIER:=b}"
: "${AI_TEXT_MODEL:=qwen2.5:7b-instruct-q4_K_M}"
: "${AI_MODEL_SOURCE:=${AI_TEXT_MODEL}}"
: "${AI_VISION_MODEL:=qwen2.5vl:7b}"
: "${AI_VISION_MODEL_SOURCE:=${AI_VISION_MODEL}}"
: "${PROXY_PORT:=8080}"
: "${OLLAMA_MODELS:=/workspace/ollama}"
export OLLAMA_HOST="${OLLAMA_HOST:-127.0.0.1:11434}"

# The token is written into the Caddyfile verbatim, so it must be a plain token: hex or
# base64url. Anything with quotes, backslashes or whitespace would need escaping and is
# refused rather than half-applied.
case "$AI_OLLAMA_AUTH_TOKEN" in
  *[!A-Za-z0-9._~+/=-]*) echo "ERROR: AI_OLLAMA_AUTH_TOKEN must be [A-Za-z0-9._~+/=-] only — use: openssl rand -hex 32" >&2; exit 1 ;;
esac
if [ "${#AI_OLLAMA_AUTH_TOKEN}" -lt 32 ]; then
  echo "ERROR: AI_OLLAMA_AUTH_TOKEN is shorter than 32 characters — this is the only thing between the internet and your sheets" >&2
  exit 1
fi

mkdir -p "$OLLAMA_MODELS"

ollama serve &
OLLAMA_PID=$!

until ollama list >/dev/null 2>&1; do echo 'waiting for ollama'; sleep 2; done

# Same pull logic as the compose files' ollama-init, for the same reasons: retry a
# multi-gigabyte pull, re-tag a mirror source to the pinned tag, and never report ready
# without the exact tag the platform's capability probe looks for.
pull_model() {
  tag="$1"; source="$2"
  if ollama show "$tag" >/dev/null 2>&1; then echo "$tag already pulled"; return 0; fi
  n=0
  until ollama pull "$source"; do
    n=$((n + 1))
    if [ "$n" -ge 5 ]; then echo "ERROR: could not pull $source after $n attempts" >&2; return 1; fi
    echo "pull failed (attempt $n) — retrying in 10s"
    sleep 10
  done
  [ "$source" = "$tag" ] || ollama cp "$source" "$tag"
  ollama show "$tag" >/dev/null 2>&1 || { echo "ERROR: $tag is missing after pull" >&2; return 1; }
  echo "$tag ready"
}
pull_model "$AI_TEXT_MODEL" "$AI_MODEL_SOURCE" || exit 1
if [ "$AI_TIER" = "b" ] && [ -n "$AI_VISION_MODEL" ]; then
  pull_model "$AI_VISION_MODEL" "$AI_VISION_MODEL_SOURCE" || exit 1
fi

# The gate. Everything except /healthz needs the exact bearer token; the healthz body
# says nothing about what is behind it. `flush_interval -1` passes Ollama's streamed
# chunks through as they arrive — the platform streams precisely so the hosting proxy
# sees bytes moving and does not close the connection at 100 s.
mkdir -p /etc/caddy
cat > /etc/caddy/Caddyfile <<CADDY
{
	admin off
	auto_https off
}

:${PROXY_PORT} {
	log {
		output stdout
	}
	respond /healthz "ok" 200

	@unauthorized {
		not header Authorization "Bearer ${AI_OLLAMA_AUTH_TOKEN}"
	}
	respond @unauthorized "unauthorized" 401

	reverse_proxy 127.0.0.1:11434 {
		flush_interval -1
		# Ollama is on loopback, and it only waives its Host check when it is
		# listening on a non-loopback address. Forward the client's Host — which
		# here is <pod-id>-8080.proxy.runpod.net — and it refuses with a bare 403
		# and an empty body, past the token gate and indistinguishable from a
		# credentials problem. Present the upstream's own host:port instead, so the
		# check passes and the server stays bound to loopback.
		header_up Host {upstream_hostport}
	}
}
CADDY

caddy run --config /etc/caddy/Caddyfile --adapter caddyfile &
CADDY_PID=$!

trap 'kill "$OLLAMA_PID" "$CADDY_PID" 2>/dev/null; exit 0' TERM INT

echo "commr inference runtime up: tier=$AI_TIER text=$AI_TEXT_MODEL vision=$AI_VISION_MODEL proxy=:$PROXY_PORT"
while kill -0 "$OLLAMA_PID" 2>/dev/null && kill -0 "$CADDY_PID" 2>/dev/null; do
  sleep 5
done
echo "ERROR: ollama or caddy exited — stopping the pod's container" >&2
kill "$OLLAMA_PID" "$CADDY_PID" 2>/dev/null || true
exit 1
