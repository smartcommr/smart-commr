.PHONY: help run migrate migrations shell createsuperuser test lint lint-imports format install dev-install \
        worker scheduler openapi seed-geo seed-options seed-demo \
        coverage licences perf-bench user-guide user-guide-check docs-docx \
        docker-dev docker-lan docker-ai docker-down docker-prod runpod-image \
        fe-install fe-dev fe-build fe-typecheck fe-test fe-bundle e2e e2e-ui

help:
	@echo "Available commands:"
	@echo "  make run             - Start development server"
	@echo "  make migrate         - Apply database migrations"
	@echo "  make migrations      - Create new migrations"
	@echo "  make shell           - Open Django shell"
	@echo "  make createsuperuser - Create admin user"
	@echo "  make test            - Run tests"
	@echo "  make lint            - Run flake8"
	@echo "  make lint-imports    - Check module boundary contracts (import-linter, W-BE-001)"
	@echo "  make format          - Run black formatter"
	@echo "  make install         - Install production dependencies"
	@echo "  make dev-install     - Install dev dependencies"
	@echo "  make worker          - Start Celery worker"
	@echo "  make scheduler       - Start Celery beat"
	@echo "  make openapi         - Export OpenAPI schema + regenerate frontend typed client"
	@echo "  make seed-geo        - Load Nigeria geo: states, LGAs, eHA MLoS wards + settlements"
	@echo "  make seed-options    - Load option-list seed from SRD Appendix A (Phase 2)"
	@echo "  make seed-demo       - Seed the full demo instance (mobilization + monitoring + reporting)"
	@echo ""
	@echo "Release gates (phase 25) — what CI runs:"
	@echo "  make coverage        - pytest with the ≥85% service-layer coverage gate"
	@echo "  make licences        - Apache-2.0 licence audit of deps + AI models (P-ADR-009)"
	@echo "  make user-guide      - Render docs/user-guide.md -> docs/user-guide.html"
	@echo "  make docs-docx       - Render the deployment runbook + user guide -> .docx"
	@echo "  make perf-bench      - p95 latency vs the W-NFR-001 targets at 10k rows"
	@echo "  make docker-dev      - Start dev stack with Docker Compose (incl. MinIO)"
	@echo "  make docker-lan      - …the same stack, reachable from another device on the LAN"
	@echo "  make docker-ai       - Start dev stack plus the optional Ollama sidecar (AI Tier A/B)"
	@echo "  make docker-host-ai  - …against Ollama on the host instead (the GPU path on macOS)"
	@echo "  make runpod-image    - Build the rented-GPU runtime image (Ollama + token proxy) for a RunPod pod"
	@echo "  make docker-down     - Stop Docker Compose stack"
	@echo "  make docker-prod     - Start prod stack with Docker Compose"
	@echo ""
	@echo "Frontend (React / Vite / TypeScript):"
	@echo "  make fe-install      - Install npm dependencies"
	@echo "  make fe-dev          - Start Vite dev server (:5173, proxies API to :8000)"
	@echo "  make fe-build        - Build React app into frontend/dist/"
	@echo "  make fe-typecheck    - Run TypeScript compiler checks"
	@echo "  make fe-test         - Run vitest unit tests"
	@echo "  make fe-bundle       - Check the initial bundle against the 300 KB gz budget"
	@echo "  make e2e             - Playwright flows + axe accessibility (needs a seeded DB)"
	@echo "  make e2e-ui          - The same suite in Playwright's UI mode"

run:
	python manage.py runserver

migrate:
	python manage.py migrate

migrations:
	python manage.py makemigrations

shell:
	python manage.py shell_plus

createsuperuser:
	python manage.py createsuperuser

test:
	pytest

# The gate CI enforces: aggregate ≥85% plus the per-module service floors and
# ScoringService's 100% branch requirement (W-NFR-007).
coverage:
	pytest -q --cov=modules --cov=common --cov-branch --cov-report=xml --cov-report=term --cov-fail-under=85
	python scripts/coverage_gate.py

licences:
	python scripts/licence_audit.py

# docs/user-guide.md is canonical; the HTML is generated so it cannot drift.
user-guide:
	python scripts/build_user_guide.py

user-guide-check:
	python scripts/build_user_guide.py --check

# The two documents that leave the repository, in the format non-technical
# readers ask for. Generated, never edited by hand.
docs-docx:
	python scripts/build_docx.py

# Not part of `make test`: it writes tens of thousands of rows and takes a minute.
perf-bench:
	python manage.py perf_bench

lint:
	flake8 .

lint-imports:
	PYTHONPATH=modules lint-imports

format:
	black .

install:
	pip install -r requirements.txt

dev-install:
	pip install -r requirements-dev.txt

worker:
	celery -A config worker --loglevel=info

scheduler:
	celery -A config beat --loglevel=info --scheduler django_celery_beat.schedulers:DatabaseScheduler

openapi:
	python manage.py spectacular --file frontend/openapi.json --format openapi-json
	cd frontend && npm run gen:api

seed-geo:
	python manage.py seed_geo

seed-options:
	python manage.py seed_option_lists

seed-demo:
	python manage.py seed_demo

docker-dev:
	docker compose -f docker-compose.dev.yml up --build

# The same stack, reachable from another device on the network.
#
# Only one setting actually differs, and it is not the bind address: compose already
# publishes on 0.0.0.0 and `ALLOWED_HOSTS=*` accepts any Host. What breaks over the LAN
# is **media** — a MinIO URL is signed for a specific host (SigV4 covers Host, so it
# cannot be rewritten afterwards), so a URL signed for `localhost` opened on a phone
# points the phone at itself. `LAN_HOST` moves the signing host and the CSP together.
#
# For an **Android handset** use `make docker-dev` and adb instead — the debug build
# permits cleartext to loopback only, deliberately (android/app/src/debug/res/xml/
# network_security_config.xml explains why), so a LAN address fails in the socket:
#     adb reverse tcp:8000 tcp:8000 && adb reverse tcp:9000 tcp:9000
docker-lan:
	@ip=$$(ipconfig getifaddr en0 2>/dev/null || ipconfig getifaddr en1 2>/dev/null); \
	if [ -z "$$ip" ]; then echo "No LAN address on en0/en1 — pass one: LAN_HOST=<ip> make docker-lan" >&2; exit 1; fi; \
	echo "Serving on http://$$ip:8000 (media signed for $$ip:9000)"; \
	LAN_HOST=$${LAN_HOST:-$$ip} docker compose -f docker-compose.dev.yml up --build

# Optional AI tier (P-ADR-006). Pulls the pinned model(s) into a persisted volume on
# first run — several GB — then serves them on the compose network only. Set
# AI_TIER=a in envs/.env or the platform will not offer the drafting buttons; AI_TIER=b
# additionally pulls AI_VISION_MODEL and enables the paper-sheet path (+12 GB RAM).
# `AI_EXTRAS=1 make docker-ai` also installs requirements-ai.txt (OpenCV deskew for
# Tier B's sheet preprocessing); without it, preprocessing falls back to Pillow.
# The dev stack **plus** the Ollama sidecar, for a host with no runtime of its own.
#
# On Apple Silicon prefer `make docker-host-ai`: Docker cannot pass the Metal GPU into a
# Linux container, so this sidecar runs on CPU — measured at 4 tok/s, which does not
# finish a vision read of a real sheet. On a Linux box with an NVIDIA GPU, add the
# overlay: `docker compose -f docker-compose.dev.yml -f docker-compose.ai-gpu.yml
# --profile ai up`.
docker-ai:
	docker compose -f docker-compose.dev.yml --profile ai up --build

# The dev stack against a runtime **on the host** — the fast path on a Mac, and the one
# to use on any machine that already runs Ollama.
#
# No sidecar is started; `AI_OLLAMA_URL` does the whole job. The check is up front
# because the failure otherwise arrives minutes later inside a Celery worker, as a
# transcription that "could not be read".
docker-host-ai:
	@curl -sf -m 3 http://localhost:11434/api/tags >/dev/null 2>&1 || { \
		echo "No Ollama on the host at :11434 — start it first (brew services start ollama), or use 'make docker-ai' for the sidecar." >&2; exit 1; }
	@echo "Using the host's Ollama (GPU-accelerated); the sidecar stays stopped."
	AI_OLLAMA_URL=http://host.docker.internal:11434 docker compose -f docker-compose.dev.yml up --build

# The inference runtime for a *rented* GPU (docs/deployment.md §7, "Renting the GPU").
# Ollama plus a bearer-token Caddy, in one image a RunPod template can run. Built for
# linux/amd64 regardless of the laptop building it — that is what the pods are. Push it
# to a registry the pod can pull from, then follow the guide.
RUNPOD_IMAGE ?= commr-ollama-runtime:0.32.4
runpod-image:
	docker build --platform linux/amd64 -t $(RUNPOD_IMAGE) deploy/runpod

docker-down:
	docker compose -f docker-compose.dev.yml down

docker-prod:
	docker compose -f docker-compose.prod.yml up --build -d

fe-install:
	cd frontend && npm install

fe-dev:
	cd frontend && npm run dev

fe-build:
	cd frontend && npm run build

fe-test:
	cd frontend && npm run test

fe-bundle:
	cd frontend && npm run build && node scripts/bundle-budget.mjs

fe-typecheck:
	cd frontend && npm run typecheck

# Runs against Django serving the built SPA on :8010 (Playwright starts it).
# Needs a seeded instance: make migrate && make seed-geo && make seed-options && make seed-demo
e2e:
	cd frontend && npm run build && npx playwright test

e2e-ui:
	cd frontend && npm run build && npx playwright test --ui
