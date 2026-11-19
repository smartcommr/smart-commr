# Deploying SMART CoMM-R to a server

> One organization, one instance, one VM (P-ADR-001, §5.2). Everything here is
> `docker compose` on a single host — no Kubernetes, no managed services, no cloud
> account beyond the VM itself. Target: a working, TLS-terminated instance in **under
> 30 commands** and well inside a working day (P-QA-3).
>
> Read §8 before you start if you want to know exactly which parts of this document
> have been rehearsed and which have not.

1. [Before you begin](#1-before-you-begin)
2. [Prepare the server](#2-prepare-the-server)
3. [DNS — two records](#3-dns--two-records)
4. [Install](#4-install)
5. [Verify](#5-verify)
6. [Backup and restore](#6-backup-and-restore)
7. [Upgrades, rollback, operations](#7-upgrades-rollback-operations)
8. [What has actually been rehearsed](#8-what-has-actually-been-rehearsed)
9. [Troubleshooting](#9-troubleshooting)
10. [Email: the bundled mail server, and staying out of spam](#10-email-the-bundled-mail-server-and-staying-out-of-spam)
11. [DHIS2: the bundled middleware and the daily indicator push](#11-dhis2-the-bundled-middleware-and-the-daily-indicator-push)

---

## 1. Before you begin

### Sizing

| Profile | vCPU | RAM | Disk | What it runs |
|---|---|---|---|---|
| `core` | 2 | 4 GB | 40 GB SSD | Everything except AI |
| `core` + AI Tier A | 2–4 | 12 GB | 60 GB | Adds report drafting (7–9B text model) |
| `core` + AI Tier B | 4 | 16 GB | 80 GB | Adds vision extraction. **A GPU is effectively required** — measured at 4 tok/s on CPU, which does not finish a sheet before the client gives up (§7) |

Disk is dominated by photographs. A programme capturing a few hundred field photos a
month will not trouble 40 GB for a year — budget growth from the media bucket, not the
database.

### You will need

- A Linux VM with a public IPv4 address. Ubuntu 22.04 or 24.04 is the reference; any
  distro with Docker Engine 24+ and the Compose plugin works.
- **Two DNS names** pointing at it (§3) — the app and its media host.
- Ports **80** and **443** open. Port 80 is needed even though nothing is served on
  it: the ACME challenge lands there.
- Outbound access to Docker Hub and Let's Encrypt. Plus a model mirror **only** if you
  enable the AI tier.
- An SMTP account, if password-reset email should work.

Nothing else leaves the host: all storage and, if enabled, all AI inference are
on-instance (P-QA-6).

---

## 2. Prepare the server

Skip whatever your provider's image already did. This is ordinary server hygiene
rather than a platform requirement — but the platform holds health data under NDPA
2023, so it is not optional either.

```bash
# a non-root user with sudo, if you are still root
adduser commr && usermod -aG sudo commr

# from your workstation: copy your key up, then turn off password login
ssh-copy-id commr@<server-ip>
sudo sed -i 's/^#\?PasswordAuthentication.*/PasswordAuthentication no/' /etc/ssh/sshd_config
sudo sed -i 's/^#\?PermitRootLogin.*/PermitRootLogin no/' /etc/ssh/sshd_config
sudo systemctl reload ssh

# firewall: SSH and the web, nothing else. Postgres, Redis and MinIO have no business
# on the public internet, and compose does not publish them.
sudo ufw allow OpenSSH && sudo ufw allow 80/tcp && sudo ufw allow 443/tcp
sudo ufw --force enable

# unattended security updates
sudo apt-get install -y unattended-upgrades
sudo dpkg-reconfigure -plow unattended-upgrades

# swap, if the VM has none — Postgres and the worker are happier with a little
sudo fallocate -l 2G /swapfile && sudo chmod 600 /swapfile && sudo mkswap /swapfile \
  && sudo swapon /swapfile && echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab
```

> **`ufw` and Docker disagree by default.** Docker writes its own iptables rules and
> can publish a port straight past `ufw`. This stack publishes only 80 and 443, which
> you are allowing anyway, so the two agree here. If you ever add a published port,
> check from *outside* the host that it is not reachable.

---

## 3. DNS — two records

```
A    commr.example.org         → <server-ip>
A    media.commr.example.org   → <server-ip>
```

Both point at the same machine. The second is not decoration.

Photographs, signed documents and attendance sheets are uploaded and fetched
**directly between the browser and object storage** over short-lived signed URLs —
they never pass through Django (P-ADR-008). MinIO therefore has to be reachable from
the browser, over HTTPS, on a name with a valid certificate. The edge proxies it there
and terminates TLS; MinIO itself is never published.

It must be a *subdomain*, not a path. A presigned URL's SigV4 signature covers the
whole canonical URI, so adding or stripping a path prefix invalidates it — and the
failure surfaces as `403 SignatureDoesNotMatch`, which reads like a credentials
problem and is not one.

Check propagation before continuing; issuing against a name that does not resolve yet
burns Let's Encrypt rate limit:

```bash
dig +short commr.example.org media.commr.example.org
```

---

## 4. Install

Each numbered line is one command.

```bash
# — Docker, if the image does not have it ————————————————
 1  sudo apt-get update && sudo apt-get install -y ca-certificates curl git
 2  curl -fsSL https://get.docker.com | sudo sh
 3  sudo usermod -aG docker "$USER" && newgrp docker

# — get the release ———————————————————————————————————
 4  sudo install -d -o "$USER" /opt/commr
 5  git clone https://github.com/<org>/smart_commr.git /opt/commr && cd /opt/commr
 6  git checkout v1.2.0                     # a tagged release, never main

# — configure —————————————————————————————————————————
 7  cp envs/.env.example envs/.env
 8  python3 scripts/generate_secrets.py     # strong SECRET_KEY / DB / MinIO secrets, in place, chmod 600
 9  ${EDITOR:-nano} envs/.env               # the block below

# — up. TLS is obtained automatically ——————————————————
10  docker compose -f docker-compose.prod.yml up -d --build
11  docker compose -f docker-compose.prod.yml ps            # every service Up / healthy
12  docker compose -f docker-compose.prod.yml logs -f web   # migrations + collectstatic, then Ctrl-C

# — seed —————————————————————————————————————————————
13  docker compose -f docker-compose.prod.yml exec web python manage.py seed_geo   # states, LGAs + eHA MLoS wards/settlements (~30 s)
14  docker compose -f docker-compose.prod.yml exec web python manage.py seed_option_lists
15  docker compose -f docker-compose.prod.yml exec web python manage.py seed_form_schemas
16  docker compose -f docker-compose.prod.yml exec web python manage.py createsuperuser

# — verify (§5 explains what each check proves) ——————————
17  curl -fsS https://commr.example.org/healthz && echo OK

# — protect it ————————————————————————————————————————
18  sudo install -m 700 -o "$USER" -d /opt/commr-backups
19  ./scripts/backup.sh /opt/commr-backups
20  (crontab -l 2>/dev/null; echo "15 2 * * * cd /opt/commr && ./scripts/backup.sh /opt/commr-backups >> /var/log/commr-backup.log 2>&1") | crontab -
```

Twenty commands, three of them the optional Docker install.

### What to set in `envs/.env` (step 9)

`generate_secrets.py` has already filled the secrets. These are the ones only you
know:

```ini
# Database. TWO naming schemes that must agree — Django reads the first three, the
# postgres image reads the second three to decide what to create on first boot.
# `generate_secrets.py` mirrors them for you; check them anyway, because getting this
# wrong produces a server that is up and an app that cannot find its database.
DB_NAME=smart_commr
PGUSER=postgres
PGPASSWORD=<generated>
POSTGRES_DB=smart_commr
POSTGRES_USER=postgres
POSTGRES_PASSWORD=<same as PGPASSWORD>

DOMAIN=commr.example.org              # Caddy gets a certificate for this
MEDIA_DOMAIN=media.commr.example.org  # …and this
ACME_EMAIL=ops@example.org            # where Let's Encrypt sends expiry warnings
ALLOWED_HOSTS=commr.example.org       # Django rejects any other Host header

# The browser's route to object storage. Must equal MEDIA_DOMAIN, and TLS must be on:
# the page is HTTPS, so an http:// media URL is blocked as mixed content — by the
# browser, and by the instance's own CSP before that.
MINIO_PUBLIC_ENDPOINT=media.commr.example.org
MINIO_PUBLIC_USE_TLS=True
MINIO_USE_TLS=False                   # the API talks plain HTTP to minio:9000 inside
                                      # the Docker network. These two genuinely differ.

TIME_ZONE=Africa/Lagos
EMAIL_BACKEND=django.core.mail.backends.smtp.EmailBackend   # password resets
EMAIL_HOST=smtp.example.org
EMAIL_HOST_USER=…
EMAIL_HOST_PASSWORD=…
DEFAULT_FROM_EMAIL=noreply@commr.example.org
```

Leave `AI_TIER=none` unless you are deploying the AI tier (§7).

### About TLS

There is no TLS step, and that is the point (P-QA-3, "TLS automatic"). The edge is
**Caddy**: it obtains certificates for both names on first request, redirects
http→https, renews in the background, and serves HTTP/2 and HTTP/3.

If the DNS records are new, rehearse against Let's Encrypt's staging CA first —
uncomment the `acme_ca` line in `docker/caddy/Caddyfile`. Staging certificates are
untrusted, but its rate limit is not something you can exhaust while getting a DNS
record right.

**Prefer nginx?** Still supported: `docker compose -f docker-compose.prod.yml
--profile nginx-edge up -d`, and drop the `caddy` service. You then own certbot
issuance and the 443 server block by hand, and you must add a media vhost yourself.

---

## 5. Verify

Do all five. The first four take a minute; the fifth catches a misconfigured media
host, which is otherwise invisible until a field worker's first photograph fails.

```bash
# 1. dependencies — database, cache, object storage
curl -fsS https://commr.example.org/healthz
# → {"status":"ok","checks":{"database":true,"cache":true,"storage":true}}

# 2. the SPA is served
curl -fsS -o /dev/null -w '%{http_code}\n' https://commr.example.org/

# 3. TLS on the media host too (403 here is correct — it means MinIO answered)
curl -s -o /dev/null -w '%{http_code}\n' https://media.commr.example.org/

# 4. http redirects to https
curl -s -o /dev/null -w '%{http_code} %{redirect_url}\n' http://commr.example.org/

# 5. background work is running
docker compose -f docker-compose.prod.yml logs worker | tail -5
```

Then, in a browser:

1. Sign in as the superuser from step 16.
2. Complete the onboarding wizard (MOB-03) — organization profile, logo upload.
   **The logo upload is the media round trip.** If it succeeds and the logo renders,
   `MEDIA_DOMAIN`, `MINIO_PUBLIC_ENDPOINT` and `MINIO_PUBLIC_USE_TLS` all agree. If it
   fails, see §9 and fix it now rather than after go-live.
3. Create a project and map one community.
4. Settings → Users: create the real accounts and assign roles. The superuser is a
   bootstrap account, not a person's login.

### Demo data (evaluation instances only)

```bash
docker compose -f docker-compose.prod.yml exec web python manage.py seed_demo
```

Builds a "Dashboard Demo" project spanning Mobilization, Monitoring, campaign
execution and Reporting, and prints two logins — a super admin, and a report author
who **cannot** read payment PII, so role-based masking is visible. It deletes and
rebuilds its own project on every run, so never point it at an instance holding real
data.

---

## 6. Backup and restore

| Component | Contents | In the backup |
|---|---|---|
| PostgreSQL | Everything: submissions, review states, facts, audit log | `pg_dump -Fc` |
| MinIO | Photographs, signed documents, rendered exports | `mc mirror` |
| `envs/.env` | Secrets | **Not included** — see below |
| `mail_dkim` volume | The DKIM private key (§10) | **Not included** — a signing secret, kept like `envs/.env` |

```bash
./scripts/backup.sh /opt/commr-backups          # → 20260730-021500/{db.dump,media/,manifest.txt}
./scripts/restore.sh /opt/commr-backups/20260730-021500
```

`restore.sh` stops the application containers first so nothing writes mid-restore,
drops and recreates the database, mirrors the media back, then starts the application
again — `migrate` runs on boot, a no-op on a matching release and the right thing on a
newer one. It asks you to type the hostname before doing any of that.

**Secrets are excluded on purpose.** Keeping `envs/.env` beside the data it protects
makes one stolen backup a complete compromise. Back it up separately, somewhere with
different access; a password manager is fine for a single file. The same goes for the
DKIM key, once, after §10.2:

```bash
docker compose -f docker-compose.prod.yml exec mail sh -c 'tar -C /etc/opendkim -cz keys' > dkim-keys.tgz
```

**Get the backups off the host.** A backup on the same disk as the database survives
`rm -rf` and nothing else. Anything works — `rclone`, `restic`, `scp` on a timer:

```bash
rclone sync /opt/commr-backups remote:commr-backups --transfers 4
```

**Retention** is a policy decision, so the scripts delete nothing. A reasonable
default is 14 daily plus 6 monthly.

**Rehearse the restore.** Quarterly, into a staging host, then sign in and look at a
record you recognise. A backup that has never been restored is a hope, not a backup.

---

## 7. Upgrades, rollback, operations

### Upgrading

```bash
cd /opt/commr
./scripts/backup.sh /opt/commr-backups     # always first
git fetch --tags && git checkout v1.3.0
docker compose -f docker-compose.prod.yml up -d --build
docker compose -f docker-compose.prod.yml exec web python manage.py seed_form_schemas
```

Migrations run on start. **The schema seeder does not**, and a release that adds a
form-schema version (the mobile app ships the same versions baked in) needs it run
explicitly. Without it every submission against the new version is refused on arrival
with "No published schema for <tool> v<n>" — the batch still returns 200, so the only
sign is the per-record result and the handset's retry. It is idempotent; run it after
every upgrade. Recreating `web` gives it a new container IP; the edge
re-resolves it through Docker's DNS, so expect a few seconds of 502 while the app
boots and then recovery **without touching the edge**.

**Rolling back:** check out the previous tag, `up -d --build`, and restore the dump
you took first. Schema changes are not automatically reversible — the dump is the
rollback, not `git`.

Mobile compatibility holds within a major version: the sync contract is versioned
(`docs/sync-contract-v1.md`) and additive changes never break an older handset.

### Upgrading **past phase 26** — assign every mobile user first

This one upgrade is a coordinated cutover rather than a rolling one. From phase 26,
a login carrying a `device_id` is refused unless the account holds at least one
project assignment (W-SYS-025), and there is deliberately **no data migration that
backfills them**. Deploy without preparing and every handset on the programme stops
signing in — including, by design, superusers.

Do the assignment *before* the upgrade window. The command works against the running
release and is safe to run early, because the gate it feeds does not exist yet:

```bash
# what would change — always first
docker compose -f docker-compose.prod.yml exec web \
  python manage.py assign_projects --project "Kano RI 2026" --role "Field Worker (CSO)" --dry-run

# then for real
docker compose -f docker-compose.prod.yml exec web \
  python manage.py assign_projects --project "Kano RI 2026" --role "Field Worker (CSO)"
```

`--email` (repeatable) names individuals instead of a whole role; `--add` widens an
existing set rather than replacing it. Afterwards, the Users page badges any account
still without one as **No mobile access** — that column is the check that nobody was
missed.

Projects themselves need no preparation: the `projects.0007` migration gives every
existing project the states of the communities already mapped into it, or every
active state if it has none yet. Trim those from the project page at leisure.

### The optional AI tier

Off by default, and a supported configuration (P-ADR-006): with `AI_TIER=none` the AI
affordances disappear and nothing else changes.

```bash
echo "AI_TIER=a" >> envs/.env        # a = report drafting · b = adds vision extraction
AI_EXTRAS=1 docker compose -f docker-compose.prod.yml --profile ai up -d --build
```

**You do not pull the models by hand.** The `ollama-init` container does it on first
start of the `ai` profile: it waits for the server, pulls `AI_TEXT_MODEL`, pulls
`AI_VISION_MODEL` **only when `AI_TIER=b`** (a Tier A instance must not spend 6 GB on a
model it will never load), retries five times because a multi-gigabyte pull over a shaky
link drops, and then verifies the tag is really there before reporting ready — an init
container that exits 0 without the model turns a failed download into a mystery at draft
time. It is idempotent, so a restart re-pulls nothing, and the weights live in the
`ollama_models` volume rather than the image.

Expect ~4.7 GB for Tier A and ~11 GB for Tier B on first start. Watch it with
`docker compose -f docker-compose.prod.yml logs -f ollama-init`; it exits 0 when both
are ready.

A manual `ollama pull` is only for an **out-of-band** case: adding a model to a running
instance without a restart, or seeding the volume on an air-gapped host (see
`AI_MODEL_SOURCE` for the mirror route, which `ollama-init` handles for you).

Before enabling either tier run `python scripts/licence_audit.py`: model tags are
licence-gated there, and an undeclared model fails the audit rather than shipping
quietly (P-ADR-009).

#### Where the inference runtime lives — one setting, three topologies

The platform never assumes the model runs in a container. **`AI_OLLAMA_URL` in
`envs/.env` is the whole decision** — the compose files read it from there and set
nothing themselves:

| Topology | `AI_OLLAMA_URL` | Start `--profile ai`? | When |
|---|---|---|---|
| **Sidecar** (default) | `http://ollama:11434` | yes | One box, self-contained. Portable; CPU-bound unless the host passes a GPU through. |
| **Runtime on the host** | `http://host.docker.internal:11434` | **no** | The host already runs Ollama, or the GPU is unreachable from a container. **The only usable option on Apple Silicon.** |
| **Shared GPU host** | `http://gpu-host.internal:11434` | **no** | One GPU machine serving several instances, or a managed endpoint. |
| **Rented GPU** (RunPod) | `https://<pod-id>-8080.proxy.runpod.net` **+ `AI_OLLAMA_AUTH_TOKEN`** | **no** | No GPU anywhere you own. The runtime image in `deploy/runpod/` puts a token-checking proxy in front of Ollama — [full guide below](#renting-the-gpu-ollama-on-runpod). |

There is deliberately **no second compose file per topology.** They differ by one line,
and a fork of the stack would drift the moment anyone touched Postgres or MinIO. The one
overlay that does exist is `docker-compose.ai-gpu.yml`, because a GPU is a *device
request* rather than a URL and fails outright on a host without the NVIDIA container
runtime — so it has to be opt-in:

```bash
docker compose -f docker-compose.prod.yml -f docker-compose.ai-gpu.yml --profile ai up -d
```

`host.docker.internal` is provided by Docker Desktop but **not by plain Linux**, which
is exactly where a cloud VM lands. The compose files map it explicitly
(`extra_hosts: host-gateway`), so the host topology works the same on a laptop and on a
VM.

#### Vision extraction needs acceleration — this is a sizing fact, not a preference

Measured on an M-series Mac with the CPU-only sidecar: **4 tokens/second**. A
photographed attendance sheet needs 1500–3000 output tokens on top of a ~5000-token
prompt (mostly image tokens), so the read was cut off by the client timeout after 747
tokens with the transcription unfinished — which surfaces to a reviewer as *"the model
could not read this image"* when the truth is that it had not finished.

So, for `AI_TIER=b`:

* **give it a GPU** — the `ai-gpu` overlay on a cloud VM, or a runtime on the host on a
  Mac. Tier B wants ≥16 GB VRAM for a 7B VLM plus a dense sheet's image tokens;
* **or raise `AI_REQUEST_TIMEOUT_SECONDS`** (1800 is a safe floor on CPU) and accept
  minutes per page. Nothing waits on a socket — extraction is a Celery task — so a
  generous timeout costs nothing but patience;
* **or run `AI_TIER=a`**, where drafting is text-only and far cheaper, or `none`.

Tier A drafting is usable on CPU. Tier B on CPU is not, and an instance that enables it
without acceleration will look broken to its reviewers rather than slow.

A bundle is read **one job per page**, so a sixteen-page register is sixteen requests in
sequence. Keep the model resident between them (`OLLAMA_KEEP_ALIVE`, 30m by default) or
reloading the weights will dominate the wall clock.

#### If your VM has no GPU (the common cloud case)

Most general-purpose cloud instances have none — Hetzner's CCX line, for example, is
dedicated vCPU with no accelerator, and their GPU offering is in the dedicated-server
range rather than Cloud. On a box like that, **a well-specified VM does not rescue Tier
B**: vision extraction is bound by memory bandwidth and cores, and 8 fast cores are
still one to two orders of magnitude off a GPU.

Rough arithmetic per page, for a 7B VLM at Q4 on 8 dedicated x86 cores (measure your
own — this is the shape, not a promise):

| | |
|---|---|
| Prompt | ~5 000 tokens, mostly image |
| Output | 1 500–3 000 tokens of strict JSON |
| Generation | ~8–15 tok/s → **3–6 minutes a page** |
| A 16-page register | **1–1.5 hours**, sequential |

That is workable as a *background batch* — finance uploads the bundle and comes back —
provided `AI_REQUEST_TIMEOUT_SECONDS` is high enough to let a page finish (1800 gives
30 minutes of headroom each). It is not workable as something anybody waits for, and it
will occupy a Celery worker for the duration.

So on a CPU-only VM, pick deliberately:

1. **`AI_TIER=a`.** Drafting is text-only, far cheaper, and genuinely usable on CPU.
   Paper sheets are then transcribed by a reviewer typing them beside the photograph,
   which is a supported route and not a degraded one — the review screen is built for
   it and the commit gate is identical.
2. **`AI_TIER=b`, accepting minutes a page.** Raise the timeout, tell reviewers the
   queue is slow, and let it run overnight.
3. **Put the runtime on a GPU box and point at it.** `AI_OLLAMA_URL=http://gpu-host:11434`
   and do not start the `ai` profile. One GPU machine can serve several instances, which
   is usually cheaper than a GPU per deployment. **Treat that link as internal**: it
   carries photographs of attendance sheets and payment sheets, so keep it on a private
   network or a tunnel, never the public internet.
4. **Rent the GPU by the hour.** No GPU box of your own? The next section walks through
   running the runtime on a RunPod pod behind a bearer token — the one topology where the
   link *does* cross the public internet, which is exactly why it ships with a proxy.
5. **`AI_TIER=none`.** Everything else in the platform is unaffected (P-ADR-006).

RAM is not the constraint on a 32 GB box — Tier B fits with room to spare. Cores and
bandwidth are.

#### Renting the GPU: Ollama on RunPod

For an instance whose VM has no GPU and whose organization has no GPU machine to share,
the fourth option is to **rent one by the hour** and point `AI_OLLAMA_URL` at it. This
section is that route end to end, on [RunPod](https://www.runpod.io). Nothing in it is
RunPod-specific in principle — any host that gives you a GPU container with an HTTPS
URL works the same way — but the steps, the port and the URL shape are RunPod's.

Read the last subsection, *what leaves your server*, before deciding. It is short and it
is the part that is a decision rather than a procedure.

##### What you are building

```
   your VM (docker compose)                       RunPod pod (one GPU)
 ┌──────────────────────────┐    HTTPS, bearer   ┌────────────────────────────────────┐
 │ web · worker · scheduler ├───────────────────►│ Caddy :8080 ── 401 unless token     │
 │   AI_OLLAMA_URL          │  <pod>-8080.proxy  │   └─► Ollama 127.0.0.1:11434        │
 │   AI_OLLAMA_AUTH_TOKEN   │    .runpod.net     │         models on /workspace (volume)│
 └──────────────────────────┘                    └────────────────────────────────────┘
```

Two facts about RunPod shape the design, and the platform already accounts for both:

* **The pod's HTTP port is a public URL.** `https://<pod-id>-8080.proxy.runpod.net`
  answers to anyone who has the pod id. Ollama has no authentication of its own, so the
  runtime image in `deploy/runpod/` puts **Caddy** in front of it: every request must
  carry `Authorization: Bearer <token>` or gets a 401, and Ollama itself listens on
  loopback only. The platform sends that header when `AI_OLLAMA_AUTH_TOKEN` is set, and
  never otherwise — the sidecar and host topologies are untouched.
* **RunPod's proxy closes any request that has produced no byte for 100 seconds**
  (a `524`). A non-streamed vision read of a dense sheet sits silent for longer than that
  on a slow card. The platform therefore **streams** every completion and re-joins the
  chunks into one body before parsing; the first chunk arrives as soon as the prompt is
  evaluated, and the connection never goes quiet. Nothing to configure — but it is why
  the image sets `OLLAMA_KEEP_ALIVE=-1`: a cold load of 6 GB of weights before the first
  token is the one thing that can still take a first byte past 100 s.

##### 1. Build and push the runtime image

RunPod pulls images from a registry, so the image has to be somewhere public or somewhere
you give RunPod credentials for. Docker Hub is the path of least resistance.

```bash
# on your laptop or the VM — the image is linux/amd64 either way
make runpod-image RUNPOD_IMAGE=docker.io/<your-hub-user>/commr-ollama-runtime:0.32.4
docker push docker.io/<your-hub-user>/commr-ollama-runtime:0.32.4
```

The tag tracks the Ollama pin in `docker-compose.prod.yml`. The image is Ollama plus a
static Caddy binary plus a 100-line entrypoint (`deploy/runpod/entrypoint.sh`) that
starts Ollama on loopback, pulls the pinned models into the volume with the same
retry-and-verify logic as `ollama-init`, writes the Caddyfile with your token and starts
the proxy. Read it; it is meant to be read.

##### 2. Generate the token

```bash
openssl rand -hex 32
```

Keep it somewhere you keep secrets. It goes in two places and must match exactly: the
pod's environment (step 4) and `envs/.env` on your VM (step 5). The entrypoint refuses
to start with a token under 32 characters or one containing anything but
`[A-Za-z0-9._~+/=-]`, so a hex string from `openssl` is the easy choice.

##### 3. Create a network volume

Pods are disposable; their container disk is wiped when the pod is terminated. Models
are ~11 GB for Tier B and the pull takes minutes on a good link, so put them on a
**network volume** that outlives the pod.

In the RunPod console: *Storage → Network Volumes → New*. **30 GB** is ample for both
pinned models with room for a replacement. Pick a **datacenter** deliberately — the pod
must be created in the same one, and this is also the choice of which country the sheets
are processed in (see *what leaves your server*). Note the region; you will filter by it
when creating the pod.

##### 4. Create the template and the pod

*Templates → New Template*, type **Pod**:

| Field | Value |
|---|---|
| Container image | `docker.io/<your-hub-user>/commr-ollama-runtime:0.32.4` |
| Container start command | leave blank — the image's entrypoint runs |
| Container disk | 20 GB (the image and Ollama's scratch; models are on the volume) |
| Volume mount path | `/workspace` |
| Expose HTTP ports | `8080` |
| Expose TCP ports | none |
| Environment variables | see below |

Environment variables on the template:

| Variable | Value | Why |
|---|---|---|
| `AI_OLLAMA_AUTH_TOKEN` | the token from step 2 | The gate. Without it the entrypoint exits rather than start an open server. Use RunPod's *secret* type for it. |
| `AI_TIER` | `b` | Pulls the vision model too. `a` for drafting only. |
| `AI_TEXT_MODEL` | same as your `envs/.env` | Provenance names this tag; the two sides must agree. |
| `AI_VISION_MODEL` | same as your `envs/.env` | Ditto. |
| `AI_MODEL_SOURCE` / `AI_VISION_MODEL_SOURCE` | optional | A mirror when the public registry is slow from that datacenter, re-tagged locally like the sidecar does. |

`OLLAMA_MODELS=/workspace/ollama` and `OLLAMA_KEEP_ALIVE=-1` are baked into the image;
override only if you know why.

Then *Pods → Deploy*, filter to the **network volume's datacenter**, attach the volume,
choose the template, and pick a card:

| Card | VRAM | Fit |
|---|---|---|
| RTX 4090 / RTX A5000 / L4 | 24 GB | **The sweet spot for Tier B.** Both models resident (~4.7 + ~6 GB) plus the vision KV cache at `AI_EXTRACT_CONTEXT_TOKENS=12288` (~6 GB) — about 17 GB, with headroom. |
| A40 / L40S | 48 GB | More than needed; fine if it is what is available or cheaper that hour. |
| RTX 3090 | 24 GB | Works. Older, often the cheapest 24 GB card on Community Cloud. |
| Anything 16 GB | 16 GB | Tier A comfortably; Tier B only just, and a dense sheet's context can tip it into unloading the text model between jobs. |

**Secure Cloud over Community Cloud** for anything that is not an experiment: a stopped
Secure pod resumes on the same hardware class and keeps its id; a Community pod can lose
its GPU to another tenant while stopped, and its IP can change. Spot/interruptible
pricing is cheaper but the pod can be reclaimed mid-extraction — the job fails closed and
the reviewer sees "could not be read", which is a poor way to save cents.

Deploy. The first start pulls the models; watch *Logs* until you see

```
qwen2.5:7b-instruct-q4_K_M ready
qwen2.5vl:7b ready
commr inference runtime up: tier=b text=… vision=… proxy=:8080
```

Subsequent starts skip the pull (`already pulled`) because the volume kept them.

Copy the **pod id** from the pod's page. Your runtime URL is
`https://<pod-id>-8080.proxy.runpod.net`.

##### 5. Point the platform at it

On the VM, in `envs/.env`:

```bash
AI_TIER=b
AI_OLLAMA_URL=https://<pod-id>-8080.proxy.runpod.net
AI_OLLAMA_AUTH_TOKEN=<the token from step 2>
# leave AI_REQUEST_TIMEOUT_SECONDS at 600 — with the stream it is an inactivity limit
```

`AI_TEXT_MODEL` and `AI_VISION_MODEL` must equal the pod's. Then recreate the services
that read the env, **without** the `ai` profile — there is no sidecar to start:

```bash
docker compose -f docker-compose.prod.yml up -d web worker scheduler
```

If the sidecar was running from an earlier configuration, stop it so it is not left
holding 11 GB of models nothing uses:

```bash
docker compose -f docker-compose.prod.yml --profile ai stop ollama ollama-init
```

##### 6. Verify — from the outside in

The gate first. Without the token the proxy must refuse; with it, Ollama must answer and
list **both** pinned tags:

```bash
URL=https://<pod-id>-8080.proxy.runpod.net
curl -s -o /dev/null -w '%{http_code}\n' $URL/api/tags                                   # → 401
curl -s -H "Authorization: Bearer <token>" $URL/api/tags | python3 -m json.tool | grep name  # → both tags
```

Then the platform's own view of it. The capabilities endpoint is what the frontend reads
to decide whether to render the AI buttons at all, and it probes the runtime for the
exact tags, so it is the end-to-end check:

```bash
curl -s -H "Authorization: Bearer <a platform access token>" https://commr.example.org/api/v1/ai/capabilities
# "drafting": true, "vision": true
```

Both `false` with the pod up means the platform cannot reach it or the tags differ — see
Troubleshooting. Finally, run a real one: upload a photographed attendance sheet, click
*Digitize*, and watch the worker:

```bash
docker compose -f docker-compose.prod.yml logs -f worker | grep -i extract
```

Expect tens of seconds a page on a 24 GB card, not the minutes of the CPU table above.
The job records the tokens it used and the wall-clock seconds; a first look at those
numbers tells you whether the card you chose is the right one.

##### Running it day to day

**The pod bills while it runs, idle or not.** A 24 GB consumer card is well under a
dollar an hour at the time of writing — check the current list — which is cheap for a
digitization week and expensive for a month of nothing. Two sane patterns:

* **Leave it up during a mobilization campaign, stop it after.** *Stop* (not *Terminate*)
  keeps the pod id and therefore the URL; the volume keeps the models; you pay only for
  storage while stopped. Resume when the next batch of sheets arrives. The platform
  needs no change — the capability probe finds the runtime again on the next request.
* **Stop it whenever no sheets are queued.** While the pod is stopped the AI buttons
  simply do not render (the probe fails closed, the platform reports `vision: false`,
  nothing errors), and reviewers type sheets beside the photograph, which is a supported
  route. The Studio comes back the moment the pod does.

**Terminating** the pod destroys the container and its id: create a new one from the same
template and volume and update `AI_OLLAMA_URL` with the new id. The token can stay.

A stopped pod still costs its container disk and the network volume — a few dollars a
month at 20 + 30 GB.

**Upgrading the runtime**: rebuild the image with the new Ollama pin (keep it equal to
the compose file's), push, edit the template's image, and *Restart* the pod. Models on
the volume carry over. Rotate the token by changing it on both sides and restarting the
pod, then recreating `web worker scheduler`.

##### What leaves your server — read this before deciding

The architecture's premise for the AI tier is **local-only inference** (P-ADR-006): the
sidecar means a photograph of an attendance sheet never leaves the instance's own host.
A rented GPU breaks that premise deliberately. Be clear about what crosses the wire:

* **To the pod**: the photograph of each page (as base64 in the request), the field names
  of the sheet's schema, and for drafting the facts digest — activity names, community
  names, counts, and the report's own text. Attendee names, phone numbers and signatures
  are on those photographs.
* **Not to the pod**: nothing else. No database access, no media credentials, no user
  identities. The pod is a function from image to JSON.
* **At rest on the pod**: nothing by design. Ollama does not persist prompts or images;
  Caddy's access log records paths and status codes, not bodies. Both stop with the pod.

Whether that is acceptable is your organization's data-protection decision, not a
technical one. Things that make it more defensible: choosing a **datacenter in a
jurisdiction you are comfortable with** (step 3 — RunPod has EU regions), a **Secure
Cloud** pod rather than Community, a token you actually rotate, and telling the people
whose data it is. Things that do not help: the proxy does not encrypt anything at rest
because there is nothing at rest, and a private-networking product from the host would
be better than a bearer token if one is available to you — the token is the floor, not
the ceiling.

If the answer is no, the other options in this section still stand: Tier A on CPU for
drafting, a reviewer typing beside the photograph for sheets, or a GPU machine of your
own on a private network.

### Day-to-day

```bash
docker compose -f docker-compose.prod.yml ps
docker compose -f docker-compose.prod.yml logs --tail=100 -f web worker
docker compose -f docker-compose.prod.yml exec web python manage.py shell
docker system prune -af --filter "until=720h"    # old images, monthly
```

Docker's json-file logs grow without bound. Cap them once in
`/etc/docker/daemon.json`, then restart Docker:

```json
{ "log-driver": "json-file", "log-opts": { "max-size": "10m", "max-file": "3" } }
```

Point any uptime monitor at `https://commr.example.org/healthz`: it returns 503 when a
required dependency is down, so it is a genuine readiness signal rather than a
liveness ping.

---

## 8. What has actually been rehearsed

A deploy document that overstates its testing is worse than none, so:

| | Status |
|---|---|
| Full stack from **a clean `git clone` + clean volumes** | ✅ executed — the only drill that proves anything, and the last one to be run. Six defects found this way, all fixed. |
| Migrations, `collectstatic`, gunicorn, worker, scheduler, bucket creation | ✅ executed |
| Seeding: geo, option lists, form schemas, demo | ✅ executed |
| `/healthz` reporting database + cache + storage | ✅ executed |
| SPA and hashed assets served through the edge | ✅ executed |
| TLS: certificate issued, HTTPS served, HSTS set, HTTP/2 negotiated | ✅ executed against Caddy's **internal CA** (`DOMAIN=localhost`) |
| **Media round trip**: signed PUT → confirm → signed GET, through the edge | ✅ executed — 200 / confirmed / 1829 bytes `image/jpeg` |
| **Backup → destroy → restore**, database *and* media | ✅ executed, verified row-for-row and object-for-object |
| Upgrade: `web` recreated onto a new IP, edge untouched | ✅ executed — `172.21.0.6 → 172.21.0.8`, recovered unaided |
| **ACME issuance from Let's Encrypt on a public name** | ❌ **not rehearsed** — needs a real domain. The code path is the one the internal CA exercised; the CA round trip is not. |
| **A genuine fresh VM** (§2, a different kernel, a slower disk) | ❌ **not rehearsed** — the drill ran on a developer machine's Docker |
| SMTP / password-reset email | ❌ **not rehearsed** — no mail account was configured |
| **The rented-GPU runtime image** (`deploy/runpod/`, §7): build, entrypoint, model pull, token gate, the platform client streaming through the proxy | ✅ executed **locally on CPU** with a 0.5B stand-in model — no token and a short token refused at start; `/healthz` 200; `/api/tags` 401 without and with a wrong token, 200 with the right one; the platform's own `OllamaClient` reported the tag available and returned a streamed completion, and reported a wrong token as a 401 naming `AI_OLLAMA_AUTH_TOKEN`. |
| **The same image on an actual RunPod pod**: GPU, network volume, the `proxy.runpod.net` URL, a real sheet through the 100 s proxy limit | ❌ **not rehearsed** — written against RunPod's documented behaviour (the 100 s first-byte limit, port and volume semantics). Run the checks in step 6 on first use and report back. |
| **The operator's own config path** (`cp .env.example` → `generate_secrets.py` → up, at prod defaults) | ✅ now rehearsed — and it had to be. The earlier drill used a hand-written env, and each place it diverged from the runbook's env hid a defect: a missing `POSTGRES_DB` (no database), and `SECURE_SSL_REDIRECT=False` (the health probe 301'd and the edge served 503s). Both found on a live deployment, both fixed, both now covered by starting the drill from the file the runbook tells you to copy. |

The unrehearsed rows are yours to run once, on the first real deployment. Everything
above them is proven, and every defect the drill caught was on the path a first-time
installer walks — which is the argument for rehearsing rather than reasoning.

---

## 9. Troubleshooting

| Symptom | Cause |
|---|---|
| **`FATAL: database "smart_commr" does not exist`** | `POSTGRES_DB` was unset or different when the volume was first initialized, so postgres created a database named after the user instead. The image runs `initdb` **only on an empty data directory**, so correcting `envs/.env` now changes nothing. Create it in place: `docker compose -f docker-compose.prod.yml exec db createdb -U postgres smart_commr`, then `restart web worker scheduler`. On a genuinely empty instance, `down -v && up -d --build` also works and destroys the volume. |
| **400 on every request** | `ALLOWED_HOSTS` does not include the name you are using |
| **Uploads fail; photographs are broken icons** | The media host. Check `MEDIA_DOMAIN` resolves, `MINIO_PUBLIC_ENDPOINT` equals it exactly, and `MINIO_PUBLIC_USE_TLS=True`. The browser console shows either a CSP refusal (origin missing from the policy) or a mixed-content block (the URL came out `http://`). |
| **`403 SignatureDoesNotMatch` on upload** | Something rewrote the Host header between browser and MinIO. The presigned signature covers it — the edge must pass it through untouched, port included. |
| **CSS/JS 404** | `collectstatic` did not run; check the `web` logs from startup |
| **`TemplateDoesNotExist: index.html`, every page 500** | The image was built before the SPA build stage existed (pre-2026-07-31). `git pull && docker compose -f docker-compose.prod.yml up -d --build web`. The image now builds the frontend itself; `frontend/dist` is gitignored and must never be copied from a developer's disk. |
| **`ValueError: Unable to configure handler 'file'`** | `logs/` is missing from the image. It is created in the Dockerfile now; if you carry a custom `.dockerignore`, exclude `logs/*.log`, never `logs/` itself. |
| **Certificate never issues** | Port 80 blocked, or DNS not propagated. `docker compose logs caddy` names which. |
| **Exports 500** | Missing pango/cairo in a custom image; the shipped Dockerfile installs them |
| **Reports stay "assembling"** | The `worker` container is down — facts are built off the request thread |
| **`Inference server returned 401`** in the worker log | The pod's token and `AI_OLLAMA_AUTH_TOKEN` in `envs/.env` differ (or the VM's is blank). Fix the env and `up -d web worker scheduler` — `envs/.env` is read only when a container is (re)created. |
| **`Inference server returned 524`** | RunPod's proxy gave up waiting for a first byte (100 s). Almost always a cold model load — 6 GB of weights read off a network volume before the first token — after the pod was just started, or because `OLLAMA_KEEP_ALIVE` was overridden. The first request after a start pays it once; if it recurs, the card is too small and is unloading between jobs. |
| **`vision: false` with the pod up and 200 on `/api/tags`** | The tags differ: `AI_VISION_MODEL` on the VM is not literally in the pod's `ollama list`. The probe wants the exact pin, `:latest` accepted. |
| **`Could not reach the inference server`, pod up** | The pod id changed (terminated and recreated) — update `AI_OLLAMA_URL`. Or the URL has the wrong port: it is the *internal* port, `-8080`, not `-11434`. |
| **Pod log: `Refusing to start an open inference server`** | `AI_OLLAMA_AUTH_TOKEN` is unset on the template. This is on purpose. |
| **Redirect loop** | `SECURE_SSL_REDIRECT=True` behind a proxy that does not forward `X-Forwarded-Proto`. Caddy does; a proxy in front of Caddy might not. |
| **Site hangs after an upgrade** | Should not happen (the edge re-resolves). If it does, `restart caddy` and file a bug. |
| **Everything 503, app looks healthy** | An edge health probe failing. Check `docker compose logs web \| grep healthz`: a **301** means the probe reached Django without `X-Forwarded-Proto` and `SECURE_SSL_REDIRECT` bounced it (fixed by `SECURE_REDIRECT_EXEMPT` in prod settings); a **400** means it sent a Host header `ALLOWED_HOSTS` rejects. The probe must log **200**. |

### Getting help

Include the release tag (`git describe --tags`), `docker compose ps`, the last 100
lines of the `web` and `caddy` logs, and the output of `/healthz`. Redact
`envs/.env` — never paste it.

---

## 10. Email: the bundled mail server, and staying out of spam

Notification email (phase 57) leaves through the stack's own send-only mail server,
the `mail` service: Postfix with DKIM signing (`boky/postfix`, MIT). Nothing about it
is a hosted service, and nothing about it is optional to get right. **A mail server
nobody configured is a mail server whose mail goes to spam**, and a domain that gets
a bad reputation keeps it for weeks. Do this section in order, and do not turn email
on for real users until §10.4 passes.

What sends, and how much: an immediate email for things addressed to one person
(a report waiting for your sign-off, a comment on your report, your report approved),
and a **digest** every 30 minutes for the review queue, which only includes what the
person has not already seen in the bell. A busy instance sends tens of emails a day,
not thousands. Volume is low by design, and that is your biggest deliverability asset.

### 10.1 Pre-flight: can this server send mail at all?

**Outbound port 25.** Direct delivery means connecting to the recipient's mail server
on port 25, and many providers block it on new servers: Hetzner (until you ask, after
the first paid invoice), AWS EC2 (until you file the removal request), DigitalOcean
(new accounts), Azure (most subscription types), Google Cloud (always, no exceptions).
Test it from the host:

```bash
nc -vz -w 5 gmail-smtp-in.l.google.com 25     # "succeeded" / "open" = you can send directly
```

- **Open:** continue to §10.2 with `RELAYHOST` blank.
- **Blocked:** either ask your provider to lift it (Hetzner: support ticket, "outgoing
  port 25 for transactional mail", give the domain and expected volume), or relay
  through a smarthost. Any SMTP relay works: your organisation's own mail server, or
  a transactional provider. Set `RELAYHOST=[smtp.example.net]:587` plus
  `RELAYHOST_USERNAME` / `RELAYHOST_PASSWORD` in `envs/.env`. With a relay, the relay's
  SPF/DKIM instructions replace §10.2's SPF line, but DKIM and DMARC below still apply.

**The IP's history.** A recycled cloud IP may already be on a blocklist. Check it
before you build a reputation on it:

```bash
# Spamhaus ZEN: no answer = not listed. (Reverse the IP: 1.2.3.4 → 4.3.2.1)
dig +short 4.3.2.1.zen.spamhaus.org
```

…and the server IP at <https://mxtoolbox.com/blacklists.aspx>. If it is listed, ask
the provider for a different IP now. It is far cheaper than delisting later.

### 10.2 DNS: five records

Use a sending name you control. These examples use `commr.example.org` and the server
IP `203.0.113.10`.

| Record | Name | Value | Why |
|---|---|---|---|
| A | `mail.commr.example.org` | `203.0.113.10` | The name the server introduces itself as. |
| **PTR** (reverse DNS) | `203.0.113.10` | `mail.commr.example.org` | Set in your **hosting provider's panel**, not your DNS zone. Must match the A record and `POSTFIX_myhostname` exactly. A missing or generic PTR (`static.10.113.0.203.clients.your-server.de`) is the single most common reason a new server's mail is refused. |
| TXT (SPF) | `commr.example.org` | `v=spf1 ip4:203.0.113.10 -all` | Only this IP may send for the domain. If the domain already has an SPF record (staff email), **add** `ip4:203.0.113.10` to it. Two SPF records is an error, and both are ignored. |
| TXT (DKIM) | `commr._domainkey.commr.example.org` | from the generated key, below | Proves each message was signed by this server and not altered. |
| TXT (DMARC) | `_dmarc.commr.example.org` | `v=DMARC1; p=none; rua=mailto:dmarc@commr.example.org; adkim=s; aspf=s` | Tells receivers what to do when SPF/DKIM fail, and sends you daily reports. Start at `p=none`; see §10.5. |

Then in `envs/.env`:

```bash
EMAIL_BACKEND=django.core.mail.backends.smtp.EmailBackend
EMAIL_HOST=mail
EMAIL_PORT=587
EMAIL_USE_TLS=False                      # the hop to `mail` never leaves the Docker network
DEFAULT_FROM_EMAIL=SMART CoMM-R <notifications@commr.example.org>
ALLOWED_SENDER_DOMAINS=commr.example.org
POSTFIX_myhostname=mail.commr.example.org
DKIM_AUTOGENERATE=true
DKIM_SELECTOR=commr
```

Start the mail server and read the DKIM record it generated:

```bash
docker compose -f docker-compose.prod.yml up -d mail web worker scheduler
docker compose -f docker-compose.prod.yml exec mail sh -c 'cat /etc/opendkim/keys/*.txt'
```

Publish the `p=…` value as the DKIM TXT record (join the quoted pieces into one string
if your DNS panel wants one line). If the `p=` value is short (about 200 characters),
the key is 1024-bit; generate a 2048-bit one with `opendkim-genkey -b 2048 -s commr -d
commr.example.org`, put the `.private` file at
`/etc/opendkim/keys/commr.example.org.private` in the `mail_dkim` volume, and publish
its `.txt` instead.

**Keep the `mail_dkim` volume, and keep a copy of the key** (§6 shows the one-line
export; store it with `envs/.env`, not with the data backups). A lost key means new
DNS and a day of failed signatures while it propagates.

Check every record once it has propagated:

```bash
dig +short A    mail.commr.example.org
dig +short -x   203.0.113.10                       # must print mail.commr.example.org.
dig +short TXT  commr.example.org                  # the SPF line
dig +short TXT  commr._domainkey.commr.example.org # the DKIM key
dig +short TXT  _dmarc.commr.example.org           # the DMARC policy
```

### 10.3 What the application already does for you

These are built in; listed so you know not to undo them:

- **Plain-text and HTML parts** in every email (HTML-only mail scores worse).
- **One-click unsubscribe** (`List-Unsubscribe` + `List-Unsubscribe-Post`, RFC 8058),
  which Gmail and Yahoo require of bulk senders and reward in everyone. A footer link
  goes to a confirmation page rather than unsubscribing on open, so corporate link
  scanners cannot unsubscribe people.
- **Links on your own host** (`FRONTEND_URL`), no shorteners, no tracking pixels.
- **`Auto-Submitted: auto-generated`**, so out-of-office replies do not answer.
- **Digest, not a flood.** A 200-record sync is one line in one email per reviewer.
- **Nothing to the inactive**: archived or deactivated users are never emailed, and a
  recipient the server refuses is not retried.

Do **not** change `DEFAULT_FROM_EMAIL` to a domain other than `ALLOWED_SENDER_DOMAINS`
(the server refuses it), and do not send anything but platform notifications from
this IP or domain. One newsletter can cost the reputation the notifications depend on.

### 10.4 Verify before real users get email

1. **A test message** through exactly the path notifications use:
   ```bash
   docker compose -f docker-compose.prod.yml exec web python manage.py send_test_email you@gmail.com
   ```
   In Gmail, open it → ⋮ → **Show original**. All three must say **PASS**:
   `SPF: PASS`, `DKIM: 'PASS' with domain commr.example.org`, `DMARC: PASS`.
2. **A score.** Go to <https://www.mail-tester.com>, copy the address it shows, and
   run `send_test_email` to it. **9/10 or better** before going live. It names each
   deduction (missing PTR, SPF softfail, blocklisted IP, …).
3. **Outlook too.** Send one to an outlook.com or hotmail.com address. Microsoft is
   the strictest with new IPs; if it lands in Junk, see §10.6.
4. **The queue is empty** afterwards: `docker compose -f docker-compose.prod.yml exec mail postqueue -p`
   should print `Mail queue is empty`. Anything stuck there shows its reason.

### 10.5 Sending reputation: building it, keeping it

A new IP and domain have no reputation, and receivers treat "no reputation" with
suspicion. You earn it with a steady, small, wanted volume.

- **Warm up.** Week 1: enable email for a handful of staff who expect it (ask them to
  open the messages and, if anything lands in spam, mark it "Not spam". That is the
  strongest positive signal there is). Week 2: one project's reviewers. Then everyone.
  Roughly: under 50 a day in week one, doubling weekly. The digest keeps a normal
  instance well inside this.
- **Watch the free dashboards.**
  - **Google Postmaster Tools** (<https://postmaster.google.com>): verify the domain with
    a TXT record, then watch *Spam rate* (keep it **under 0.1%**, never reach 0.3%)
    and *IP/Domain reputation*.
  - **Microsoft SNDS** (<https://sendersupport.olc.protection.outlook.com/snds/>) and
    **JMRP**: register the IP to see how Outlook rates it and to receive complaint
    reports.
- **Read the DMARC reports** arriving at `dmarc@…`. They list every server that
  sent mail as your domain and whether it passed. After two weeks in which only this
  server appears and everything passes, tighten the policy: `p=quarantine`, and after
  another clean month, `p=reject`. That stops anyone else sending as your domain.
- **Keep the list clean.** Deactivate users who leave (they then stop receiving mail).
  Watch for refusals in the log, below. An address that keeps bouncing should be
  corrected in the user's profile or the user deactivated: sending to dead addresses
  is how a small sender becomes a "spammer".
- **Keep it human.** Notification subjects already say what happened ("Approved: Week
  41 weekly report"). Don't change templates to marketing language ("Don't miss…",
  all caps, exclamation marks).
- **Separate if you share a domain.** If staff email also uses `example.org`, consider
  sending notifications from a subdomain (`notify.example.org`) so that a problem with
  one never drags down the other. The steps are the same with the subdomain throughout.

Operational checks, weekly at first:

```bash
docker compose -f docker-compose.prod.yml logs --since 24h mail | grep -E "status=(bounced|deferred)"   # refusals and delays
docker compose -f docker-compose.prod.yml exec mail postqueue -p                                       # anything stuck
docker compose -f docker-compose.prod.yml logs --since 24h worker | grep -i "notification email"       # app-side refusals
```

`status=bounced` with `550 5.1.1` = the address does not exist: fix or deactivate the
user. `status=deferred` = temporary; Postfix retries for days on its own.

### 10.6 Troubleshooting

| Symptom | Cause → fix |
|---|---|
| **Everything lands in spam** | Run §10.4 step 2. The score names it. Usual order: no PTR / PTR ≠ HELO name; DKIM record missing or truncated; SPF missing the IP; a blocklisted IP. |
| **`Connection timed out` to remote :25 in `logs mail`** | Outbound port 25 is blocked (§10.1). Request unblock or set `RELAYHOST`. |
| **`550 5.7.1` … `Client host rejected` / `blocked using`** | The IP is on a blocklist. Delist through the list's own page (Spamhaus: <https://check.spamhaus.org>), after fixing why. Or move to a clean IP. |
| **`550 5.7.26` (Gmail) / `unauthenticated sender`** | DMARC failed: SPF and DKIM both missing or not aligned with the From domain. Check §10.2 records and that `DEFAULT_FROM_EMAIL`'s domain is `ALLOWED_SENDER_DOMAINS`. |
| **`DKIM: neutral (body hash did not verify)`** | Something rewrote the message after signing (an outbound relay adding a footer). Sign at the last hop, or let the relay sign. |
| **Outlook/Hotmail: Junk, or `S3150`/`S3140` refusals** | A new IP with no Microsoft reputation. Register in SNDS/JMRP, keep warming up; if refusals persist, submit the IP at <https://sender.office.com>. |
| **`Sender address rejected: not owned by user` / relay denied** | `DEFAULT_FROM_EMAIL` domain is not in `ALLOWED_SENDER_DOMAINS`. |
| **Nothing arrives, no errors** | `NOTIFICATIONS_EMAIL_ENABLED` is `False`, `EMAIL_BACKEND` is still the console backend, or the `worker`/`scheduler` is down (immediate email is sent by the worker, digests are scheduled by the scheduler). |
| **`[SSL: CERTIFICATE_VERIFY_FAILED]` from web/worker** | `EMAIL_USE_TLS=True` against the internal `mail` service. Set it to `False`: that hop never leaves the Docker network. |
| **A new DKIM key after a rebuild** | The `mail_dkim` volume was removed. Republish the new key, or restore the volume from backup. |

---

## 11. DHIS2: the bundled middleware and the daily indicator push

Every day at 02:00 the platform computes eHA's CoMM-R indicators from approved records
and pushes them to the **DHIS2 middleware**, which maps them and publishes to DHIS2
(phase 58). The platform never holds DHIS2 credentials. The middleware is its own
image, started by this stack under the compose profile `dhis2`. Without the profile it
does not run and nothing else changes. Payload, catalogue and mapping guide:
[`docs/dhis2-indicator-push.md`](dhis2-indicator-push.md).

### 11.1 Enable

```bash
# 1. The middleware's own settings: DHIS2 URL, credentials, data set.
cp envs/.env.middleware.example envs/.env.middleware
$EDITOR envs/.env.middleware            # COMMR_HOST_HEADER = your DOMAIN

# 2. A shared signing secret: the same value in both files.
python3 -c "import secrets; print(secrets.token_urlsafe(32))"
#    envs/.env             → DHIS2_MIDDLEWARE_WEBHOOK_SECRET=<it>
#    envs/.env.middleware  → COMMR_WEBHOOK_SECRET=<it>

# 3. Start it with the rest of the stack (an image tag other than the default goes
#    in the shell, because compose does not read envs/.env for substitution).
export DHIS2_MIDDLEWARE_IMAGE=<registry>/commr-dhis2-middleware:<tag>
docker compose -f docker-compose.prod.yml --profile dhis2 up -d

# 4. Register its webhook and issue its token (idempotent; the token prints once).
docker compose -f docker-compose.prod.yml exec web python manage.py bootstrap_middleware
#    paste the token into envs/.env.middleware → COMMR_API_TOKEN=<it>
docker compose -f docker-compose.prod.yml --profile dhis2 up -d dhis2-middleware
```

To keep the profile on for every later `up`, including upgrades, export
`COMPOSE_PROFILES=dhis2` in the deploy user's shell profile, or pass `--profile dhis2`
every time. The same applies to the AI profile.

### 11.2 Verify

1. Settings → Integrations → **Indicators**: *Sends to* lists "DHIS2 middleware" and
   *Next scheduled push* is tomorrow at 02:00.
2. Press **Push indicators now**. The toast reports the values queued. On the
   **Delivery log** tab, the `indicators.snapshot` row turns `delivered`.
3. On the middleware side, its logs show the signature verified and a `dataValueSets`
   import summary.
4. Optional backfill: have the middleware pull `GET /api/v1/public/aggregates/indicators?period_from=…&period_to=…`
   for up to 12 months at a time.

### 11.3 Operating it

| Need | How |
|---|---|
| Change the push time | `INDICATOR_PUSH_HOUR` in `envs/.env` (hour, in `TIME_ZONE`), then restart `scheduler` |
| Re-send now | **Push indicators now**, or *Send indicators* on one webhook row |
| A delivery failed | Delivery log → *Retry* resends the identical signed payload; the next daily push also covers the same two months |
| Rotate the token | `bootstrap_middleware --rotate-token`, update `COMMR_API_TOKEN`, restart `dhis2-middleware` |
| Rotate the signing secret | Change both env values, re-run `bootstrap_middleware`, restart `dhis2-middleware` |
| Stop pushing | Pause the webhook on the Webhooks tab. The daily job then computes nothing |
| Backups | `scripts/backup.sh` also dumps `commr_middleware` (as `middleware.dump`) when it exists. Restore it with `pg_restore -d commr_middleware --clean` |

### 11.4 Troubleshooting

| Symptom | Cause → fix |
|---|---|
| Delivery log: `Name or service not known` | The `dhis2` profile is not up, or the webhook URL is not `http://dhis2-middleware.commr.internal:8000/…` |
| Middleware pulls return **400** | It called `web:8000` without the public `Host` header. Set `COMMR_HOST_HEADER` to `DOMAIN` |
| Middleware rejects every delivery as unsigned | The two secrets differ. Re-run step 2 of §11.1 and `bootstrap_middleware` |
| Pull returns fewer values than the push | The token's principal has a geo or project scope. Issue it for an unrestricted administrator |
| *Push indicators now* is disabled | No active webhook subscribes to `indicators.snapshot`. Run `bootstrap_middleware`, or tick the event on the Webhooks tab |

