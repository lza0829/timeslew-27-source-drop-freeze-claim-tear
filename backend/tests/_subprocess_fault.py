"""子进程辅助：带 TIMESLEW_FAULT=relock 跑一遍半截切源，回滚成功则退出码 0。"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402

MAIN = 1
c = TestClient(app, raise_server_exceptions=False)
c.patch("/api/钟规", json={"source_down_policy": "切源"})
t = c.post("/api/校时单", json={"device_id": 1, "source_id": MAIN, "mode": "缓变"}).json()
tid = t["id"]
before = next(x for x in c.get("/api/校时单").json() if x["id"] == tid)

r = c.patch(f"/api/源钟/{MAIN}", json={"reachable": 0})
after_src = next(s for s in c.get("/api/源钟").json() if s["id"] == MAIN)
after = next(x for x in c.get("/api/校时单").json() if x["id"] == tid)

ok = (
    r.status_code == 500
    and after_src["reachable"] == 1
    and after["source_id"] == MAIN
    and after["target_ms"] == before["target_ms"]
    and after["source_version"] == 0
    and c.post(f"/api/拧表/{tid}", json={"apply_ms": 500}).status_code == 200
)
print("SUBPROCESS ROLLBACK", "PASS" if ok else "FAIL")
sys.exit(0 if ok else 1)
