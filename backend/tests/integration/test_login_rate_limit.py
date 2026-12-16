"""Login rate limiting counts failed attempts only.

A judging panel shares one venue IP and each judge's one-click demo login is a successful login;
counting those locked the sixth judge out (found 16 Dec). Brute force is still capped: five failed
attempts per IP per minute, plus the per-account lockout after MAX_FAILED_LOGINS.
"""

from __future__ import annotations

from fastapi.testclient import TestClient

GOOD = {"email": "ca@demo.munimai.local", "password": "demo-ca-pass"}
BAD = {"email": "ca@demo.munimai.local", "password": "wrong-password"}


def test_many_successful_logins_from_one_ip_are_not_limited(api_client: TestClient) -> None:
    for _ in range(12):
        assert api_client.post("/api/v1/auth/login", json=GOOD).status_code == 200


def test_failed_logins_are_limited_per_ip(api_client: TestClient) -> None:
    for _ in range(5):
        assert api_client.post("/api/v1/auth/login", json=BAD).status_code == 401
    blocked = api_client.post("/api/v1/auth/login", json=GOOD)
    assert blocked.status_code == 429
    assert blocked.json()["code"] == "RATE_LIMITED"
