"""共享测试夹具：独立临时库 + TestClient，跑完即弃，不碰仓库内 data/。

用法：from harness import fresh_client
"""
from __future__ import annotations

import os
import sys
import tempfile

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

# 在导入 app 之前钉好独立数据库
_TMP_DB = tempfile.mktemp(prefix="timeslew-test-", suffix=".db")
os.environ["TIMESLEW_DB"] = _TMP_DB

from fastapi.testclient import TestClient  # noqa: E402

from app.db import connect, init_schema  # noqa: E402
from app.main import app  # noqa: E402
from app.seed import seed_if_empty  # noqa: E402


def reset_database() -> None:
    """清空并重建为种子状态，保证每个测试臂拿到干净的两设备/两可达源/默认冻结口径。"""
    conn = connect()
    try:
        tables = [r["name"] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
        ).fetchall()]
        conn.execute("PRAGMA foreign_keys = OFF")
        for name in tables:
            conn.execute(f"DROP TABLE IF EXISTS {name}")
        conn.commit()
        init_schema(conn)
        conn.commit()
    finally:
        conn.close()
    seed_if_empty()


def fresh_client(raise_server_exceptions: bool = True) -> TestClient:
    reset_database()
    return TestClient(app, raise_server_exceptions=raise_server_exceptions)


def get(client: TestClient, path: str):
    r = client.get(f"/api{path}")
    assert r.status_code == 200, r.text
    return r.json()


def source(client: TestClient, source_id: int) -> dict:
    return next(s for s in get(client, "/源钟") if s["id"] == source_id)


def ticket(client: TestClient, ticket_id: int) -> dict:
    return next(t for t in get(client, "/校时单") if t["id"] == ticket_id)


def open_ticket(client: TestClient, *, device_id: int = 1, source_id: int = 1, mode: str = "缓变") -> dict:
    r = client.post("/api/校时单", json={"device_id": device_id, "source_id": source_id, "mode": mode})
    assert r.status_code == 200, r.text
    return r.json()


def set_policy(client: TestClient, policy: str, *, auto_unfreeze: int | None = None) -> None:
    body = {"source_down_policy": policy}
    if auto_unfreeze is not None:
        body["auto_unfreeze"] = auto_unfreeze
    r = client.patch("/api/钟规", json=body)
    assert r.status_code == 200, r.text


def set_reachable(client: TestClient, source_id: int, reachable: int):
    return client.patch(f"/api/源钟/{source_id}", json={"reachable": reachable})


def slew(client: TestClient, ticket_id: int, apply_ms: int = 500):
    return client.post(f"/api/拧表/{ticket_id}", json={"apply_ms": apply_ms})


def step(client: TestClient, ticket_id: int):
    return client.post(f"/api/拨表/{ticket_id}")


PASS = "PASS"
FAIL = "FAIL"
