"""Regression: recon runs that share the same demo-clock time must list newest first.

Bug seen on 16 Dec: several runs carried as_of = 14 Dec 10:30 (frozen demo clock), the list was
ordered by as_of only, and the UI opened an older run whose items had moved to a newer run, so the
table said "No reconciliation items found" while ITC was at risk.
"""

from __future__ import annotations

from fastapi.testclient import TestClient


def _login(client: TestClient) -> str:
    resp = client.post(
        "/api/v1/auth/login",
        json={"email": "ca@demo.munimai.local", "password": "demo-ca-pass"},
    )
    assert resp.status_code == 200, resp.text
    return str(resp.json()["csrf_token"])


def test_runs_with_same_as_of_list_newest_first(api_client: TestClient) -> None:
    csrf = _login(api_client)
    businesses = api_client.get("/api/v1/businesses").json()
    kid = next(b["id"] for b in businesses if b["legal_name"].startswith("Kittur"))

    run_ids: list[str] = []
    for _ in range(3):
        resp = api_client.post(
            f"/api/v1/businesses/{kid}/recon-runs",
            json={"period": "2026-11", "basis": "IMS_LIVE", "sync": True},
            headers={"X-CSRF-Token": csrf},
        )
        assert resp.status_code == 200, resp.text
        run_id = resp.json()["run_id"]
        assert run_id
        run_ids.append(run_id)

    listed = api_client.get(f"/api/v1/businesses/{kid}/recon-runs?period=2026-11").json()["items"]
    same_time = [r for r in listed if r["id"] in run_ids]
    assert len({r["as_of"] for r in same_time}) == 1, "precondition: demo clock did not move"
    assert listed[0]["id"] == run_ids[-1]
    assert [r["id"] for r in same_time] == list(reversed(run_ids))
