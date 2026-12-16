"""Release smoke test against a running MunimAI (local or deployed), per PLAN Section 18.5.

Usage (from backend/):  uv run python -m scripts.smoke --base-url https://<space>.hf.space
Checks: /health, /ready, demo login, a typed owner question in the chat simulator gets a cited reply.
Exit code 0 only when every check passes.
"""

from __future__ import annotations

import argparse
import sys
import time
import uuid

import httpx

OWNER_PHONE = "+919000000101"


def check(name: str, ok: bool, detail: str = "") -> bool:
    print(f"[{'PASS' if ok else 'FAIL'}] {name}{f'  ({detail})' if detail else ''}")
    return ok


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--email", default="ca@demo.munimai.local")
    parser.add_argument("--password", default="demo-ca-pass")
    parser.add_argument("--timeout", type=float, default=45.0)
    args = parser.parse_args()

    results: list[bool] = []
    with httpx.Client(base_url=args.base_url.rstrip("/"), timeout=30, follow_redirects=True) as c:
        r = c.get("/health")
        results.append(check("health", r.status_code == 200, str(r.status_code)))
        r = c.get("/ready")
        results.append(check("ready", r.status_code == 200, r.text[:120]))
        r = c.get("/")
        results.append(check("SPA served", r.status_code == 200 and "<div id=" in r.text))

        r = c.post("/api/v1/auth/login", json={"email": args.email, "password": args.password})
        if not check("demo login", r.status_code == 200, str(r.status_code)):
            return 1
        csrf = r.json()["csrf_token"]

        question = f"What is the GST rate on cement? ({uuid.uuid4().hex[:6]})"
        r = c.post(
            "/api/v1/sim/messages",
            data={
                "from_phone": OWNER_PHONE,
                "client_message_id": str(uuid.uuid4()),
                "kind": "text",
                "text": question,
            },
            headers={"X-CSRF-Token": csrf},
        )
        results.append(
            check("send owner message", r.status_code in (200, 201, 202), str(r.status_code))
        )

        deadline = time.monotonic() + args.timeout
        reply = ""
        while time.monotonic() < deadline and not reply:
            thread = c.get("/api/v1/sim/threads", params={"phone": OWNER_PHONE}).json()
            msgs = thread.get("messages", [])
            asked_at = next((i for i, m in enumerate(msgs) if m.get("body") == question), None)
            if asked_at is not None:
                later = [m for m in msgs[asked_at + 1 :] if m.get("direction") == "OUTBOUND"]
                reply = later[0]["body"] if later else ""
            if not reply:
                time.sleep(1.5)
        results.append(check("cited reply received", "2523" in reply, reply[:100]))

    passed = all(results)
    print("SMOKE", "PASSED" if passed else "FAILED")
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
