from __future__ import annotations
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from app.db import db
from app.services.common import row_to_dict
from app.services.reach import handle_source_down, handle_source_up

router = APIRouter(tags=["源钟旁读"])


class SourcePatch(BaseModel):
    reachable: int | None = None
    offset_ms: int | None = None
    weight: int | None = None


@router.get("/掉线审计")
def list_reach_audit(limit: int = 50):
    with db() as conn:
        rows = conn.execute(
            "SELECT * FROM reach_audit ORDER BY id DESC LIMIT ?", (min(limit, 200),)
        ).fetchall()
        return [row_to_dict(r) for r in rows]


@router.patch("/源钟/{source_id}")
def patch_source(source_id: int, body: SourcePatch):
    with db() as conn:
        row = conn.execute("SELECT * FROM sources WHERE id=?", (source_id,)).fetchone()
        if not row:
            raise HTTPException(404, "源钟不存在")
        old_reachable = row["reachable"]
        reachable = body.reachable if body.reachable is not None else old_reachable
        offset_ms = body.offset_ms if body.offset_ms is not None else row["offset_ms"]
        weight = body.weight if body.weight is not None else row["weight"]

        # 可达性变更 + 在途单联动放在同一事务：任一步失败由 db() 整体回滚到变更前
        conn.execute(
            "UPDATE sources SET reachable=?, offset_ms=?, weight=? WHERE id=?",
            (reachable, offset_ms, weight, source_id),
        )
        if old_reachable and not reachable:
            handle_source_down(conn, source_id)
        elif not old_reachable and reachable:
            handle_source_up(conn, source_id)
        return row_to_dict(conn.execute("SELECT * FROM sources WHERE id=?", (source_id,)).fetchone())


@router.get("/源钟")
def list_sources():
    with db() as conn:
        return [row_to_dict(r) for r in conn.execute("SELECT * FROM sources ORDER BY id").fetchall()]
