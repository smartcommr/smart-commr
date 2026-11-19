#!/usr/bin/env python3
"""
Light load-sanity for the sync batch endpoint — P-QA-8 smoke (NOT CI-gating).

Fires ~50 concurrent batch pushes at a running instance and reports latency
percentiles. Run against docker-dev after seeding a user; eyeball that the p95
stays well under the 3 s target and nothing 5xxs.

    python scripts/sync_load_smoke.py --email admin@example.com --password '***' --concurrency 50
"""

import argparse
import json
import statistics
import time
import urllib.error
import urllib.request
import uuid
from concurrent.futures import ThreadPoolExecutor


def call(method, url, token=None, body=None):
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req) as resp:
            return resp.status
    except urllib.error.HTTPError as exc:
        return exc.code


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base-url", default="http://localhost:8000")
    ap.add_argument("--email", required=True)
    ap.add_argument("--password", required=True)
    ap.add_argument("--concurrency", type=int, default=50)
    args = ap.parse_args()

    api = args.base_url.rstrip("/") + "/api/v1"
    device_id = f"load-{uuid.uuid4().hex[:8]}"

    req = urllib.request.Request(
        f"{api}/auth/login",
        data=json.dumps({"email": args.email, "password": args.password, "device_id": device_id}).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req) as resp:
        token = json.loads(resp.read().decode())["data"]["access"]

    def push(batch_no):
        body = {"device_id": device_id, "batch_no": batch_no, "records": [{"client_uuid": str(uuid.uuid4()), "tool_code": "smoke", "payload": {}, "seq": batch_no}]}
        t0 = time.perf_counter()
        status = call("POST", f"{api}/sync/batch", token=token, body=body)
        return status, time.perf_counter() - t0

    with ThreadPoolExecutor(max_workers=args.concurrency) as pool:
        results = list(pool.map(push, range(args.concurrency)))

    latencies = sorted(d for _, d in results)
    p95 = latencies[int(len(latencies) * 0.95) - 1]
    print(f"pushes={len(results)} ok={sum(1 for s, _ in results if s == 200)} p50={statistics.median(latencies):.3f}s p95={p95:.3f}s max={latencies[-1]:.3f}s")


if __name__ == "__main__":
    main()
