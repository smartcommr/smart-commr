"""
Django settings for the SMART CoMM-R Platform (smart_commr).

Modular monolith per the Holistic Architecture Document (P-ADR-001):
apps live under modules/ and are referenced by short label because
modules/ is injected onto sys.path below.
"""

import os
import sys
from datetime import timedelta
from pathlib import Path

from celery.schedules import crontab
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent.parent

load_dotenv(BASE_DIR / "envs/.env")

# Add modules/ to sys.path so apps can be referenced by short label (e.g. "refdata" not "modules.refdata")
sys.path.insert(0, os.path.join(BASE_DIR, "modules"))

SECRET_KEY = os.getenv("SECRET_KEY", "change-me-in-production")

_debug_env = os.getenv("DEBUG", "True")
DEBUG = _debug_env not in ("False", "false", "0")

ALLOWED_HOSTS = os.getenv("ALLOWED_HOSTS", "*").split(",")

SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")

# ---------------------------------------------------------------------------
# Security headers (W-NFR-003, architecture §9.1)
# ---------------------------------------------------------------------------
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"
X_FRAME_OPTIONS = "DENY"

#: SHA-256 of the inline theme guard in `frontend/index.html` (see the CSP below).
THEME_GUARD_SCRIPT_HASH = "sha256-rpbyzqQpNfMk0KERp/bywiqRPR4O8qEIXrDQ/EcQXtA="

# The Content-Security-Policy is assembled further down, after the MinIO settings it
# depends on — media lives on another origin (P-ADR-008), and the policy has to name it.

# ---------------------------------------------------------------------------
# Applications
# ---------------------------------------------------------------------------

DJANGO_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django.contrib.postgres",
]

# Short labels — modules/ is on sys.path. Order roughly follows the
# import-linter layering (low layers first).
MODULES: list[str] = [
    "audit",
    "identity",
    "refdata",
    "media_svc",
    "organization",
    "projects",
    "forms_engine",
    "workflow",
    "mobilization",
    "monitoring",
    "syncapi",
    "reporting",
    "integration",
    "notifications",
    "ai_gateway",
]

FRONTEND_APPS = [
    "frontend",
]

THIRD_PARTY = [
    "rest_framework",
    "rest_framework_simplejwt",
    "rest_framework_simplejwt.token_blacklist",
    "django_filters",
    "drf_spectacular",
    "django_celery_results",
    "django_celery_beat",
    "corsheaders",
]

INSTALLED_APPS = DJANGO_APPS + MODULES + THIRD_PARTY + FRONTEND_APPS

# ---------------------------------------------------------------------------
# Middleware
# ---------------------------------------------------------------------------

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "common.middleware.SecurityHeadersMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "corsheaders.middleware.CorsMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "frontend/dist"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

# ---------------------------------------------------------------------------
# Database — PostgreSQL 16 is the only store (P-ADR-010)
# ---------------------------------------------------------------------------

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": os.getenv("DB_NAME", "smart_commr"),
        "USER": os.getenv("PGUSER", "postgres"),
        "PASSWORD": os.getenv("PGPASSWORD", "postgres"),
        "HOST": os.getenv("PGHOST", "127.0.0.1"),
        "PORT": os.getenv("PGPORT", "5432"),
    }
}

# ---------------------------------------------------------------------------
# Cache (Redis)
# ---------------------------------------------------------------------------

CACHES = {
    "default": {
        "BACKEND": "django_redis.cache.RedisCache",
        "LOCATION": os.getenv("REDIS_CACHE_URL", "redis://127.0.0.1:6379/1"),
        "OPTIONS": {"CLIENT_CLASS": "django_redis.client.DefaultClient"},
        "KEY_PREFIX": "smart_commr",
        "TIMEOUT": 300,
    }
}

# ---------------------------------------------------------------------------
# Django REST Framework
# ---------------------------------------------------------------------------

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "rest_framework_simplejwt.authentication.JWTAuthentication",
        "rest_framework.authentication.SessionAuthentication",
    ],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"],
    "DEFAULT_PAGINATION_CLASS": "common.pagination.StandardPagination",
    "DEFAULT_FILTER_BACKENDS": ["django_filters.rest_framework.DjangoFilterBackend"],
    "PAGE_SIZE": 20,
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
    # `?format=` is OURS, not DRF's. Several export endpoints take the output format
    # as a query parameter (`?format=png|jpeg|pdf|xlsx`) and render the bytes
    # themselves; DRF's content-negotiation override would intercept the same
    # parameter first and 404 every value that is not a registered renderer — which
    # it silently did to the problem-tree and stakeholder-matrix downloads before
    # phase 21 caught it. Disabling the override hands the parameter back to the
    # views; nothing in the platform relied on DRF's version of it.
    "URL_FORMAT_OVERRIDE": None,
    # Scoped throttles guard the anonymous auth endpoints (W-SYS-001 / W-NFR-003);
    # applied per-view via throttle_scope, so authenticated APIs are unaffected.
    "DEFAULT_THROTTLE_RATES": {
        "login": os.getenv("THROTTLE_LOGIN", "10/min"),
        "password_reset": os.getenv("THROTTLE_PASSWORD_RESET", "5/min"),
        # The machine surface (/api/v1/public/, SAD §4.2). A floor the platform
        # enforces itself so a misconfigured fetch loop cannot hammer the API even
        # when the operator's reverse-proxy limits are missing.
        "public_api": os.getenv("THROTTLE_PUBLIC_API", "120/min"),
    },
}

SPECTACULAR_SETTINGS = {
    "TITLE": "SMART CoMM-R Platform API",
    "DESCRIPTION": "REST API for the SMART CoMM-R Platform (Mobilization component). The OpenAPI schema is the contract for the React typed client and the mobile sync consumers.",
    "VERSION": "1.0.0",
    "SERVE_INCLUDE_SCHEMA": False,
}

# ---------------------------------------------------------------------------
# JWT — W-SYS-001: short-lived access (15 min) + rotating refresh
# ---------------------------------------------------------------------------

SIMPLE_JWT = {
    "ACCESS_TOKEN_LIFETIME": timedelta(minutes=int(os.getenv("JWT_ACCESS_LIFETIME_MINUTES", "15"))),
    "REFRESH_TOKEN_LIFETIME": timedelta(days=int(os.getenv("JWT_REFRESH_LIFETIME_DAYS", "7"))),
    "ROTATE_REFRESH_TOKENS": True,
    "BLACKLIST_AFTER_ROTATION": True,
    "ALGORITHM": "HS256",
    "SIGNING_KEY": SECRET_KEY,
}

# The rotating refresh token is delivered in an httpOnly cookie scoped to the
# auth routes only (W-SYS-001) — it never rides along on ordinary API calls.
# The short-lived access token is returned in the body and held in FE memory.
JWT_REFRESH_COOKIE_NAME = "commr_refresh"
JWT_REFRESH_COOKIE_PATH = "/api/v1/auth"
JWT_COOKIE_SAMESITE = "Lax"
JWT_COOKIE_SECURE = not DEBUG  # forced True in prod.py

# Custom JWT claim carrying the bound mobile device_id (architecture §9.1); read
# by the sync API to enforce token ↔ batch device match (syncapi, Phase 6).
JWT_DEVICE_CLAIM = "device_id"

# custom User (W-SYS-001, W-BE-002) — set before the first migrate of any app.
AUTH_USER_MODEL = "identity.User"

# Account lockout (W-SYS-001).
LOGIN_MAX_FAILED_ATTEMPTS = int(os.getenv("LOGIN_MAX_FAILED_ATTEMPTS", "10"))
LOGIN_LOCKOUT_MINUTES = int(os.getenv("LOGIN_LOCKOUT_MINUTES", "30"))

# Base URL of the React SPA — used to build password-reset links.
FRONTEND_URL = os.getenv("FRONTEND_URL", "http://localhost:5173")

# ---------------------------------------------------------------------------
# Celery
# ---------------------------------------------------------------------------

CELERY_BROKER_URL = os.getenv("CELERY_BROKER_URL", "redis://127.0.0.1:6379/0")
CELERY_RESULT_BACKEND = os.getenv("CELERY_RESULT_BACKEND", "redis://127.0.0.1:6379/0")

CELERY_ACCEPT_CONTENT = ["json"]
CELERY_TASK_SERIALIZER = "json"
CELERY_RESULT_SERIALIZER = "json"
# Same default as TIME_ZONE below: a crontab entry ("02:00") must mean Lagos time,
# not UTC, or the daily indicator push lands an hour off its documented slot.
CELERY_TIMEZONE = os.getenv("TIME_ZONE", "Africa/Lagos")
CELERY_ENABLE_UTC = True

CELERY_BROKER_CONNECTION_RETRY_ON_STARTUP = True
CELERY_TASK_ACKS_LATE = True
CELERY_WORKER_PREFETCH_MULTIPLIER = 1
CELERY_WORKER_CONCURRENCY = int(os.getenv("CELERY_WORKER_CONCURRENCY", "2"))

CELERY_BEAT_SCHEDULER = "django_celery_beat.schedulers:DatabaseScheduler"

# Hour of day (CELERY_TIMEZONE) the CoMM-R indicator snapshot is pushed (phase 58).
INDICATOR_PUSH_HOUR = int(os.getenv("INDICATOR_PUSH_HOUR", "2"))

# Populated as phases land (e.g. retention purges, export cleanup).
CELERY_BEAT_SCHEDULE: dict = {
    # Phase 56: read notifications older than 90 days go, nightly.
    "notifications-purge-read": {"task": "notifications.tasks.purge_read_notifications", "schedule": 24 * 60 * 60},
    # Phase 57: the review-queue digest email.
    "notifications-digest": {"task": "notifications.tasks.send_notification_digests", "schedule": int(os.getenv("NOTIFICATIONS_DIGEST_MINUTES", "30")) * 60},
    # Phase 58: the CoMM-R indicator snapshot to the DHIS2 middleware, daily.
    "integration-indicator-push": {"task": "integration.tasks.push_indicator_snapshot", "schedule": crontab(hour=INDICATOR_PUSH_HOUR, minute=0)},
}

# ---------------------------------------------------------------------------
# MinIO object storage (P-ADR-008) — media bypasses the API via signed URLs
# ---------------------------------------------------------------------------

MINIO_ENDPOINT = os.getenv("MINIO_ENDPOINT", "127.0.0.1:9000")
# Where the **browser** reaches MinIO, used only when signing URLs for clients. It
# differs from MINIO_ENDPOINT whenever the API and the browser are on different sides of
# a network boundary — in compose the API uses `minio:9000`, which no browser can
# resolve, so a URL signed for that host is unusable by the client it was minted for.
# A presigned URL's signature covers the Host header, so this cannot be rewritten after
# the fact: it has to be signed for the host the browser will ask for.
MINIO_PUBLIC_ENDPOINT = os.getenv("MINIO_PUBLIC_ENDPOINT", "").strip() or MINIO_ENDPOINT
MINIO_ACCESS_KEY = os.getenv("MINIO_ACCESS_KEY", "minioadmin")
MINIO_SECRET_KEY = os.getenv("MINIO_SECRET_KEY", "minioadmin")
MINIO_BUCKET = os.getenv("MINIO_BUCKET", "commr-media")
# MinIO's own default. Pinned so signing never has to ask the endpoint for it; change it
# only when pointing at real S3 in another region.
MINIO_REGION = os.getenv("MINIO_REGION", "us-east-1")
MINIO_USE_TLS = os.getenv("MINIO_USE_TLS", "False") in ("True", "true", "1")
# …and separately, whether the **browser** reaches it over TLS. These differ in every
# real deployment: the API talks plain HTTP to `minio:9000` inside the Docker network,
# while the browser must use HTTPS or the page (served over TLS) blocks the request as
# mixed content — and our own CSP blocks it first. One flag could not express that, so
# a production instance had no working media at all: uploads failed and every
# photograph rendered as a broken icon. Defaults to MINIO_USE_TLS, which is right for
# the single-host development case.
MINIO_PUBLIC_USE_TLS = os.getenv("MINIO_PUBLIC_USE_TLS", str(MINIO_USE_TLS)) in ("True", "true", "1")
MINIO_SIGNED_URL_TTL_MINUTES = int(os.getenv("MINIO_SIGNED_URL_TTL_MINUTES", "15"))  # W-NFR-003: ≤ 15 min

# Content-Security-Policy — emitted by common.middleware.SecurityHeadersMiddleware
# (declared here, next to the MinIO origin it has to allow). The SPA is served
# same-origin by whitenoise (hashed assets, no inline scripts); Tailwind/Recharts set
# inline *style attributes*, so style-src needs 'unsafe-inline'.
#
# Media is PUT/GET directly to MinIO (P-ADR-008), which is a **different origin** from
# the SPA, so it must be named in img-src/connect-src or the browser blocks the
# instance's own photographs. `CSP_MEDIA_ORIGINS` is the origin(s) the **browser**
# reaches MinIO at — behind nginx that is the public host, not `MINIO_ENDPOINT`, which
# is only how the API process reaches storage.
#
# The fallback to MINIO_ENDPOINT is correct for the single-host case and harmless
# otherwise. Without it, a fresh instance renders every uploaded image as a broken icon
# with nothing in the logs to explain why — and the Tier-B review screen, whose entire
# job is comparing a transcription against a photograph, is unusable that way.
_CSP_MEDIA_ORIGINS = os.getenv("CSP_MEDIA_ORIGINS", "").strip() or f"{'https' if MINIO_PUBLIC_USE_TLS else 'http'}://{MINIO_PUBLIC_ENDPOINT}"
_csp_extra = f" {_CSP_MEDIA_ORIGINS}" if _CSP_MEDIA_ORIGINS else ""
CONTENT_SECURITY_POLICY = os.getenv(
    "CONTENT_SECURITY_POLICY",
    "; ".join(
        [
            "default-src 'self'",
            # The one inline script in the SPA shell: the theme FOUC guard, which must
            # run *before* the bundle so a dark-theme instance does not flash white on
            # every load. It is allowed by **hash**, not by `unsafe-inline` — the
            # difference being that a hash permits exactly this script and nothing an
            # injection could add. `test_theme_guard_hash_matches_the_shipped_script`
            # recomputes it from frontend/index.html, so editing the guard without
            # updating this constant fails the build rather than silently disabling it
            # (which is how phase 25's e2e run found it disabled in the first place).
            f"script-src 'self' '{THEME_GUARD_SCRIPT_HASH}'",
            "style-src 'self' 'unsafe-inline'",
            f"img-src 'self' data: blob:{_csp_extra}",
            "font-src 'self' data:",
            f"connect-src 'self'{_csp_extra}",
            "object-src 'none'",
            "base-uri 'self'",
            "frame-ancestors 'none'",
            "form-action 'self'",
        ]
    ),
)

# Upload validation (W-NFR-003). Per-kind MIME allow-lists live in media_svc.services.
MEDIA_MAX_UPLOAD_BYTES = int(os.getenv("MEDIA_MAX_UPLOAD_BYTES", str(25 * 1024 * 1024)))  # 25 MB default
MEDIA_LOGO_MAX_BYTES = int(os.getenv("MEDIA_LOGO_MAX_BYTES", str(2 * 1024 * 1024)))  # org logo ≤ 2 MB (MOB-03)

# Tabular exports render inline up to this many rows; larger ones go async (W-SYS-031).
EXPORT_ASYNC_ROW_THRESHOLD = int(os.getenv("EXPORT_ASYNC_ROW_THRESHOLD", "5000"))
# W-REP-010: a zip of field reports renders one Word document per report, so the
# inline/async line is drawn in *documents*, not rows, and far lower; and one download
# is capped so a careless "export all" cannot build for an hour.
EXPORT_ASYNC_BUNDLE_THRESHOLD = int(os.getenv("EXPORT_ASYNC_BUNDLE_THRESHOLD", "10"))
FIELD_REPORT_ZIP_MAX = int(os.getenv("FIELD_REPORT_ZIP_MAX", "500"))

# A queued report-facts build that has neither finished nor failed within this many
# seconds is treated as stalled, so the Studio can offer a retry instead of showing a
# progress bar for a build no worker will ever run (W-REP-002).
REPORT_FACTS_BUILD_TIMEOUT_SECONDS = int(os.getenv("REPORT_FACTS_BUILD_TIMEOUT_SECONDS", "300"))

# ---------------------------------------------------------------------------
# AI tier (P-ADR-006, SAD §5.5/§7.3) — optional, local-only, off by default
# ---------------------------------------------------------------------------
# `none` is the supported default configuration, not a degraded one: an instance
# without the tier loses the "Draft with AI" buttons and nothing else (W-NFR-008 —
# the inference sidecar is an opt-in compose profile, never a mandatory container).
#
#   none  no AI at all
#   a     report drafting (7–9B Q4 text model)
#   b     adds vision extraction of photographed attendance sheets (SAD §13)
AI_TIER = os.getenv("AI_TIER", "none").strip().lower()

# The sidecar binds inside the compose network only — never publish 11434.
AI_OLLAMA_URL = os.getenv("AI_OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/")
# Blank on every private topology. Set only when the runtime is a *rented* GPU behind a
# token-checking proxy (deployment.md §7, "Renting the GPU"): the client then sends it
# as `Authorization: Bearer …` on every request. Ollama itself has no authentication —
# the proxy in front of it does the checking, so this pairs with the pod's setting.
AI_OLLAMA_AUTH_TOKEN = os.getenv("AI_OLLAMA_AUTH_TOKEN", "").strip()
# Pinned tag, not a floating one: a report's provenance names the model that wrote
# it, and "latest" would make that record meaningless (P-QA-7).
AI_TEXT_MODEL = os.getenv("AI_TEXT_MODEL", "qwen2.5:7b-instruct-q4_K_M")
# Tier B's VLM, pinned for the same reason — a committed transcription names the
# model that read the page. Placeholder until the SAD §13.1 benchmark on 20–30 real
# sheets and the P-ADR-009 licence audit choose one; `vision` stays false while this
# is blank, so a half-configured Tier B advertises nothing.
AI_VISION_MODEL = os.getenv("AI_VISION_MODEL", "qwen2.5vl:7b")
# CPU inference on the reference hardware is minutes-per-draft (SAD §8.1), so the
# timeout is generous — the job is a Celery task, nothing is waiting on a socket.
AI_REQUEST_TIMEOUT_SECONDS = int(os.getenv("AI_REQUEST_TIMEOUT_SECONDS", "600"))
AI_DRAFT_MAX_TOKENS = int(os.getenv("AI_DRAFT_MAX_TOKENS", "800"))
# W-REP-011. The text model's context window (Ollama `num_ctx`) — a synthesis digest
# is ~6k tokens, so the default must clear it; and the digest budget itself, so a
# project with 400 field reports produces a bounded prompt with an honest note about
# what was left out rather than a silently truncated one.
AI_TEXT_CONTEXT_TOKENS = int(os.getenv("AI_TEXT_CONTEXT_TOKENS", "8192"))
SYNTHESIS_MAX_REPORTS = int(os.getenv("SYNTHESIS_MAX_REPORTS", "40"))
SYNTHESIS_SECTION_CHARS = int(os.getenv("SYNTHESIS_SECTION_CHARS", "600"))
SYNTHESIS_DIGEST_CHARS = int(os.getenv("SYNTHESIS_DIGEST_CHARS", "20000"))
# A full sheet of `{value, confidence}` cells is a lot of JSON per row, so the
# extraction budget is much larger than a draft's — a truncated object fails the job
# and loses the whole page, which is the one failure worth over-provisioning against.
AI_EXTRACT_MAX_TOKENS = int(os.getenv("AI_EXTRACT_MAX_TOKENS", "4096"))
# The whole window — image tokens + prompt + answer share it. Ollama defaults to 4096 for
# all three together, which is not enough to transcribe a page: measured on qwen2.5vl:7b
# against a 1240×1754 sheet,
#
#     image + prompt  = 3411 tokens   (fixed cost, before a single cell is written)
#     each row        ≈   245 tokens  (nine cells of {value, confidence})
#
# so the 4096 default has room for under three rows and truncates the rest — the job then
# fails on unparseable JSON after minutes of inference. 12288 covers a ~36-row sheet, which
# is past the size a CoMM-R attendance page holds; 8192 would cap out around 19.
#
# The window costs RAM for the KV cache (5.8 → 6.2 GB going from 4096 to 8192 on this
# model), so a memory-tight instance can lower it — but lower it deliberately, knowing the
# row ceiling it buys. Every run records what it actually used on the job, and one that
# finishes with under 15% headroom logs a warning, so the sheet that nearly overflowed
# announces itself before the one that does.
AI_EXTRACT_CONTEXT_TOKENS = int(os.getenv("AI_EXTRACT_CONTEXT_TOKENS", "12288"))

# ---------------------------------------------------------------------------
# Email (password reset — W-SYS-001)
# ---------------------------------------------------------------------------

EMAIL_BACKEND = os.getenv("EMAIL_BACKEND", "django.core.mail.backends.console.EmailBackend")
EMAIL_HOST = os.getenv("EMAIL_HOST", "")
EMAIL_PORT = int(os.getenv("EMAIL_PORT", "587"))
EMAIL_HOST_USER = os.getenv("EMAIL_HOST_USER", "")
EMAIL_HOST_PASSWORD = os.getenv("EMAIL_HOST_PASSWORD", "")
EMAIL_USE_TLS = os.getenv("EMAIL_USE_TLS", "True") in ("True", "true", "1")
DEFAULT_FROM_EMAIL = os.getenv("DEFAULT_FROM_EMAIL", "noreply@smart-commr.local")
# Phase 57: notification email. Off switches email only — the bell carries on.
NOTIFICATIONS_EMAIL_ENABLED = os.getenv("NOTIFICATIONS_EMAIL_ENABLED", "True") in ("True", "true", "1")
# Where a mail client's one-click unsubscribe POST is sent. Blank = FRONTEND_URL, which
# is right whenever Django serves the SPA and the API on one host (production).
NOTIFICATIONS_API_BASE_URL = os.getenv("NOTIFICATIONS_API_BASE_URL", "")

# ---------------------------------------------------------------------------
# Auth password validation
# ---------------------------------------------------------------------------

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

# ---------------------------------------------------------------------------
# Internationalisation — en now, ha-ready (W-NFR-005)
# ---------------------------------------------------------------------------

LANGUAGE_CODE = "en-us"
TIME_ZONE = os.getenv("TIME_ZONE", "Africa/Lagos")
USE_I18N = True
USE_TZ = True

# ---------------------------------------------------------------------------
# Static / media
# ---------------------------------------------------------------------------

STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
# Only include frontend/dist once it has been built (make fe-build).
_frontend_dist = BASE_DIR / "frontend/dist"
STATICFILES_DIRS = [_frontend_dist] if _frontend_dist.exists() else []

MEDIA_URL = "/media/"
MEDIA_ROOT = BASE_DIR / "media"

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# ---------------------------------------------------------------------------
# CORS
# ---------------------------------------------------------------------------

CORS_ALLOWED_ORIGINS = os.getenv("CORS_ALLOWED_ORIGINS", "http://localhost:5173").split(",")
CORS_ALLOW_CREDENTIALS = True

# ---------------------------------------------------------------------------
# Logging — structured-ish console + rotating file; no print() anywhere
# ---------------------------------------------------------------------------

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "verbose": {
            "format": "[{asctime}] {levelname} {name} {message}",
            "style": "{",
        },
    },
    "handlers": {
        "console": {
            "class": "logging.StreamHandler",
            "formatter": "verbose",
        },
        "file": {
            "class": "logging.handlers.TimedRotatingFileHandler",
            "filename": BASE_DIR / "logs/smart_commr.log",
            "when": "midnight",
            "backupCount": 7,
            "formatter": "verbose",
        },
    },
    "root": {
        "handlers": ["console"],
        "level": "INFO",
    },
    "loggers": {
        "django": {
            "handlers": ["console", "file"],
            "level": os.getenv("DJANGO_LOG_LEVEL", "INFO"),
            "propagate": False,
        },
    },
}
