"""Proxy management endpoint tests."""
from __future__ import annotations

from sqlmodel import Session, select

from db.database import ProxyModel, engine


def test_list_proxies_empty(client):
    resp = client.get("/api/proxies")
    assert resp.status_code == 200
    data = resp.json()
    assert isinstance(data, list)
    assert len(data) == 0


def test_add_proxy(client):
    resp = client.post("/api/proxies", json={"url": "http://127.0.0.1:7890"})
    assert resp.status_code == 201
    data = resp.json()
    assert data["url"] == "http://127.0.0.1:7890"
    assert "region" not in data


def test_add_and_list_proxy(client):
    client.post("/api/proxies", json={"url": "http://127.0.0.1:7890"})
    resp = client.get("/api/proxies")
    data = resp.json()
    assert len(data) == 1


def test_delete_proxy(client):
    create_resp = client.post("/api/proxies", json={"url": "http://127.0.0.1:7890"})
    proxy_id = create_resp.json()["id"]
    del_resp = client.delete(f"/api/proxies/{proxy_id}")
    assert del_resp.status_code == 200
    # Verify deleted
    list_resp = client.get("/api/proxies")
    assert len(list_resp.json()) == 0


def test_update_proxy_active_state_is_idempotent(client):
    proxy_id = client.post("/api/proxies", json={"url": "http://127.0.0.1:7891"}).json()["id"]

    first = client.patch(f"/api/proxies/{proxy_id}", json={"is_active": False})
    second = client.patch(f"/api/proxies/{proxy_id}", json={"is_active": False})

    assert first.status_code == second.status_code == 200
    assert first.json()["is_active"] is second.json()["is_active"] is False
    assert client.patch(f"/api/proxies/{proxy_id}", json={}).status_code == 422
    assert client.patch(f"/api/proxies/{proxy_id}", json={"is_active": "false"}).status_code == 422


def test_legacy_proxy_routes_are_absent(client):
    assert client.post("/api/proxies/bulk", json={"proxies": []}).status_code != 201
    assert client.delete("/api/proxies/invalid").status_code != 200
    assert client.patch("/api/proxies/1/toggle").status_code != 200
    assert client.post("/api/proxies/check").status_code != 202


def test_bulk_add_proxies(client):
    resp = client.post("/api/proxies/batch", json={
        "proxies": ["http://1.1.1.1:8080", "http://2.2.2.2:8080"],
    })
    assert resp.status_code == 201
    list_resp = client.get("/api/proxies")
    assert len(list_resp.json()) == 2


def test_delete_all_proxies(client):
    client.post("/api/proxies/batch", json={
        "proxies": ["http://1.1.1.1:8080", "http://2.2.2.2:8080"],
    })

    resp = client.delete("/api/proxies")

    assert resp.status_code == 200
    assert resp.json() == {"ok": True, "deleted": 2}
    assert client.get("/api/proxies").json() == []


def test_delete_invalid_proxies_only_removes_success_count_less_than_fail_count(client):
    client.post("/api/proxies/batch", json={
        "proxies": [
            "http://bad.example:8080",
            "http://good.example:8080",
            "http://untested.example:8080",
        ],
    })
    with Session(engine) as session:
        bad = session.exec(select(ProxyModel).where(ProxyModel.url == "http://bad.example:8080")).one()
        bad.success_count = 1
        bad.fail_count = 3
        good = session.exec(select(ProxyModel).where(ProxyModel.url == "http://good.example:8080")).one()
        good.success_count = 3
        good.fail_count = 1
        untested = session.exec(select(ProxyModel).where(ProxyModel.url == "http://untested.example:8080")).one()
        untested.success_count = 0
        untested.fail_count = 0
        session.add(bad)
        session.add(good)
        session.add(untested)
        session.commit()

    resp = client.delete("/api/proxies?status=invalid")

    assert resp.status_code == 200
    assert resp.json() == {"ok": True, "deleted": 1}
    remaining_urls = {item["url"] for item in client.get("/api/proxies").json()}
    assert remaining_urls == {"http://good.example:8080", "http://untested.example:8080"}
