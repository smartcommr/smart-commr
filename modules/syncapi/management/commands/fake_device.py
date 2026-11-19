"""
Scripted mobile device exercising the full sync round-trip (Phase 6 acceptance).

Speaks the real HTTP contract against a running instance (default docker-dev):
logs in with a device_id (binding the JWT claim), pulls all three streams, pushes
three batches — replaying batch #2 to prove byte-identical idempotency (P-QA-2) —
then re-pulls the inbox from its cursor. Later phases reuse it for round-trip tests.

    python manage.py fake_device --email admin@example.com --password '***'
"""

import json
import urllib.error
import urllib.request

from django.core.management.base import BaseCommand, CommandError

from common.mixins import uuid7


class Command(BaseCommand):
    help = "Drive the sync API end-to-end (login, pull, push ×3 incl. retry, re-pull)."

    def add_arguments(self, parser):
        parser.add_argument("--base-url", default="http://localhost:8000")
        parser.add_argument("--email", required=True)
        parser.add_argument("--password", required=True)
        parser.add_argument("--device-id", default="fake-device-001")
        parser.add_argument("--tool-code", default="mob05_stakeholder")
        parser.add_argument("--community", default=None, help="Optional community UUID for record scoping.")
        parser.add_argument("--dip-day", default=None, help="DIPDayPlan UUID — required for rep07_tally / rep06_noncompliance.")

    # -- tiny JSON-over-HTTP client (stdlib only) --------------------------- #
    def _call(self, method, url, token=None, body=None):
        headers = {"Content-Type": "application/json"}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req) as resp:
                return resp.status, json.loads(resp.read().decode())
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read().decode() or "{}")

    def handle(self, *args, **opts):
        if opts["tool_code"] in ("rep07_tally", "rep06_noncompliance") and not opts["dip_day"]:
            raise CommandError(f"--dip-day is required for {opts['tool_code']} (capture is gated on an approved DIP day).")
        base = opts["base_url"].rstrip("/")
        api = f"{base}/api/v1"
        device_id = opts["device_id"]

        # 1) Login with device binding.
        status, body = self._call("POST", f"{api}/auth/token", body={"email": opts["email"], "password": opts["password"], "device_id": device_id})
        if status != 200 or not body.get("status"):
            raise CommandError(f"Login failed ({status}): {body.get('message')}")
        token = body["data"]["access"]
        self.stdout.write(self.style.SUCCESS(f"Logged in as {opts['email']} (device={device_id})"))

        # 2) Pull all three streams.
        #
        # The schema stream is kept, not just counted: a device captures against the
        # highest version it holds (P-QA-5), so the push below binds that version
        # instead of a hardcoded 1 — which is how a v2 tool (REP-07/REP-06 since
        # phase 47) gets validated against its own rules rather than v1's.
        versions = {}
        for stream in ("schemas", "reference", "inbox"):
            st, b = self._call("GET", f"{api}/sync/{stream}", token=token)
            data = b.get("data") or {}
            if stream == "schemas":
                for item in data.get("items") or []:
                    code, version = item.get("code"), item.get("version") or 1
                    if version > versions.get(code, 0):
                        versions[code] = version
            self.stdout.write(f"  pull {stream}: {st} keys={list(data)} next_cursor={data.get('next_cursor')}")
        form_version = versions.get(opts["tool_code"], 1)
        self.stdout.write(f"  capturing {opts['tool_code']} against v{form_version}")

        # 3) Push three batches; a record per batch. Send a schema-valid payload
        # for the known tools so the pushed records pass validation and can be
        # approved in /review (round-trip demo); unknown tools fall back to {}.
        def make_payload(batch_no):
            tool = opts["tool_code"]
            if tool == "mob05_stakeholder":
                return {
                    "community": opts["community"],
                    "name": f"Synced Stakeholder {batch_no}",
                    "role_in_community": "Community leader",
                    "influence_level": "high",
                    "interest_level": "high" if batch_no % 2 else "low",
                    "reason": "Holds decision-making authority in the community.",
                    "engagement_strategy": ["meetings"],
                }
            if tool == "mob02_screening":
                screening = {
                    "name": f"Synced Mobilizer {batch_no}",
                    "phone": f"0803000{batch_no:04d}",
                    "qualifications": ["hnd_bsc"],
                    "languages": ["hausa", "english"],
                    "experience_band": "5-10",
                }
                # v3 asks for the discipline; v1/v2 refuse the key.
                if form_version >= 3:
                    screening["discipline"] = "public_health"
                return screening
            # Campaign execution (REP-07/06) — needs an approved DIP day to run
            # against (M-REP-004 context-gating). The cross-checks mirror the
            # device, so these payloads are deliberately rule-clean: immunized ≤
            # under-5, used+returned ≤ received, zero-dose ≤ immunized, missed ≤
            # unimmunized, every missed child carrying its reason.
            if tool == "rep07_tally":
                base = {
                    "dip_day": opts["dip_day"],
                    "implementation_date": "2026-08-03",
                    "identifiers": {"recorder_name": f"Recorder {batch_no}", "first_household_landmark": "Blue mosque"},
                    "surveillance": {"afp_cases_seen": 0, "guinea_worm_seen": False},
                    "vaccine_accountability": [{"vaccine": "nopv2", "vials_received": 10, "vials_used": 6, "vials_returned": 3}],
                }
                if form_version < 2:
                    return {
                        **base,
                        "households": [{"n": n, "children_u5": 4, "children_immunized": 3} for n in range(1, 4)],
                        "out_of_house": {"streets": 2, "schools": 1},
                        "zero_dose": {"months_0_11": 1, "months_12_59": 1},
                    }
                # v2: the day recorded at the door — zero-dose and missed children on
                # the card, sites as their own cards, the same-day revisit on the
                # household that was flagged.
                return {
                    **base,
                    "households": [
                        {"n": 1, "children_u5": 4, "children_immunized": 4, "zero_dose_0_11": 1, "zero_dose_12_59": 1},
                        {"n": 2, "children_u5": 4, "children_immunized": 3},
                        {
                            "n": 3, "children_u5": 4, "children_immunized": 2,
                            "children_absent": 1, "absent_reason_code": "farm",
                            "children_noncompliant": 1, "noncompliance_reason_code": "child_sick",
                            "head_name": f"Malam Audu {batch_no}", "location_street": "Off Zaria Road",
                        },
                    ],
                    "out_of_house_sites": [
                        {"n": 1, "site_type": "motor_park", "children_immunized": 5},
                        {"n": 2, "site_type": "school", "children_immunized": 4},
                    ],
                    "revisits": [
                        {
                            "household_number": "3", "revisited": "yes", "revisit_date": "2026-08-03",
                            "children_immunized_on_revisit": 1, "children_not_immunized": 1,
                            "who_intervened_code": "traditional_leader",
                        },
                    ],
                }
            if tool == "rep06_noncompliance":
                row = {"settlement": "Unguwar Rimi", "household_number": str(batch_no), "children_absent_count": 1, "revisited": "no"}
                if form_version < 2:
                    return {"dip_day": opts["dip_day"], "implementation_date": "2026-08-03", "rows": [{**row, "reason_code": "placeholder_pending_eha"}]}
                # v2: the revisit tool, carrying the household back from the tally.
                return {
                    "dip_day": opts["dip_day"],
                    "implementation_date": "2026-08-04",
                    "rows": [{**row, "origin_tally_household_n": batch_no, "absent_reason_code": "market"}],
                }
            return {}

        def make_batch(batch_no):
            return {
                "device_id": device_id,
                "batch_no": batch_no,
                "records": [
                    {
                        "client_uuid": str(uuid7()),
                        "tool_code": opts["tool_code"],
                        "form_version": form_version,
                        "payload": make_payload(batch_no),
                        "community": opts["community"],
                        "captured_at": "2026-07-20T09:00:00Z",
                        "seq": batch_no,
                    }
                ],
            }

        batches = {n: make_batch(n) for n in (1, 2, 3)}
        responses = {}
        for n in (1, 2, 3):
            st, b = self._call("POST", f"{api}/sync/batch", token=token, body=batches[n])
            responses[n] = b.get("data")
            statuses = [r["status"] for r in (responses[n] or {}).get("results", [])]
            self.stdout.write(f"  push batch {n}: {st} record_statuses={statuses}")

        # 4) Retry batch #2 — must replay byte-for-byte (P-QA-2).
        st, b = self._call("POST", f"{api}/sync/batch", token=token, body=batches[2])
        replay = b.get("data")
        if replay != responses[2]:
            raise CommandError("Batch #2 retry did NOT return a byte-identical response — idempotency broken.")
        self.stdout.write(self.style.SUCCESS("  retry batch 2: byte-identical replay ✓"))

        # 5) Re-pull inbox from the cursor.
        st, b = self._call("GET", f"{api}/sync/inbox", token=token)
        self.stdout.write(f"  re-pull inbox: {st} outcomes={len((b.get('data') or {}).get('outcomes', []))}")
        self.stdout.write(self.style.SUCCESS("fake_device round-trip complete."))
