# Phase 57 — Notification email and the bundled mail server

## Status: ☑ done (backend + web + ops); live DNS/deliverability on a real server is an operator step (§10)

## Goal
Notifications by email, open source end to end (asked 2026-10-15). Decisions taken with Salim: **hybrid cadence** (immediate for what is addressed to one person, a digest for the review queue), a **bundled mail server** rather than an external relay, and a **detailed guide** to staying out of spam and keeping the sending reputation.

## Requirement IDs
W-SYS-002, W-NFR-005 (operable by a small team), P-ADR-009 (open-source licences).

## Depends on
56.

## Tasks
- [x] Mailer (`notifications/mailer.py`): plain-text + HTML templates, org name, `FRONTEND_URL` links, RFC 8058 `List-Unsubscribe` + `List-Unsubscribe-Post`, `Auto-Submitted`; a refused recipient is logged and not retried
- [x] Immediate send: queued `on_commit` by `notify()` for immediate-mode rows; `send_notification_email` retries transport failures with backoff (~1 h); a row is emailed once (`emailed_at`)
- [x] Digest: `send_notification_digests` on beat every `NOTIFICATIONS_DIGEST_MINUTES` (30); unread + un-emailed digest rows only, one email per person, capped list + "and N more"; `skip_locked` so two runs cannot double-send
- [x] Unsubscribe: signed token (1 year), public `POST /api/v1/notifications/unsubscribe` (GET is refused — link scanners), SPA confirmation page `/unsubscribe`; queued rows follow a changed preference, so "never" cancels a pending digest
- [x] Kill switch `NOTIFICATIONS_EMAIL_ENABLED` (bell unaffected); `manage.py send_test_email <addr>`
- [x] Prod compose `mail`: `boky/postfix:v5.1.0-alpine` (MIT), no published port, `ALLOWED_SENDER_DOMAINS`, DKIM autogenerate into `mail_dkim`, spool volume, optional `RELAYHOST`; settings from `envs/.env` (documented in `.env.example`)
- [x] Dev compose `mailpit` (`axllent/mailpit:v1.31.2`, MIT) on :8025; dev web/worker forced to it so dev never emails a real person
- [x] Guide: `docs/deployment.md` §10 — port-25 pre-flight and relay fallback, blocklist check, five DNS records (A, PTR, SPF, DKIM, DMARC) with verification commands, what the app already does, verification (Gmail "Show original", mail-tester ≥ 9/10, Outlook, queue), warm-up, Google Postmaster / Microsoft SNDS+JMRP, DMARC `none → quarantine → reject`, list hygiene, subdomain isolation, weekly log checks, troubleshooting table; §6 backs up the DKIM key as a secret
- [x] Tests: `notifications/tests/test_email.py` (immediate once with both parts + headers, kill switch, digest grouping/read-skipping/no double send, unsubscribe incl. forged token and queued rows, POST-only public endpoint, inactive users, test command)

## Acceptance
- [x] An approved report emails its author once; a review-queue burst arrives as one digest line
- [x] Verified live on the dev stack: worker → Mailpit for the test command, an immediate notice and a 9-recipient digest, headers intact
- [x] Verified the pinned Postfix image: DKIM key generated at `/etc/opendkim/keys/<domain>.txt` (2048-bit, selector `commr`), own-domain sender accepted, foreign sender refused `554 5.7.1`
- [x] `make test` (notifications, identity, workflow suites), `make lint`, `make lint-imports`, `make fe-test`, `make fe-bundle`
- [ ] On UAT: §10.1–10.4 — port 25 or relay, five DNS records, `send_test_email` PASS/PASS/PASS, mail-tester ≥ 9/10

## Notes / decisions log
- **Asynchronous bounces are not parsed.** Postfix accepts and later bounces to a Return-Path nobody reads; parsing DSNs would need an inbound mailbox, which a send-only server deliberately does not have. §10.5 has the operator read `status=bounced` from the log weekly and fix or deactivate the user. Revisit if volume grows.
- **Pinned v5.1.0, not v6.** The image's next major switches DKIM signing to rspamd and auto-imports OpenDKIM keys; the guide's paths are v5's. Upgrade knowingly.
- **TLS on the internal hop is off** (`EMAIL_USE_TLS=False`): the submission port's certificate is self-signed and the hop never leaves the Docker network. Outbound to recipients Postfix uses opportunistic TLS.
