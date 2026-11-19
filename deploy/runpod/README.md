# Inference runtime for a rented GPU

Ollama behind a bearer-token Caddy, packaged as one image for a RunPod GPU pod. The
platform points at it with two lines in `envs/.env`:

```
AI_OLLAMA_URL=https://<pod-id>-8080.proxy.runpod.net
AI_OLLAMA_AUTH_TOKEN=<the same token you gave the pod>
```

The full walkthrough — choosing a card, the network volume, the template, wiring the
platform, verifying, costs, and what leaves your server — is in
[`docs/deployment.md` §7, "Renting the GPU: Ollama on RunPod"](../../docs/deployment.md#renting-the-gpu-ollama-on-runpod).

Build and push (from the repository root):

```bash
make runpod-image RUNPOD_IMAGE=docker.io/<you>/commr-ollama-runtime:0.32.4
docker push docker.io/<you>/commr-ollama-runtime:0.32.4
```
