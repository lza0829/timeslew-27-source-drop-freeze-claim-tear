from __future__ import annotations
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from app.db import db
from app.services.common import now_iso, row_to_dict
from app.services.reach import (
    get_rules, relock_to_source, write_audit,
)
from app.services import drop_veil

router = APIRouter(tags=["校时单"])


class OpenSync(BaseModel):
    device_id: int
    source_id: int
    mode: str = Field(description="步进 或 缓变")


def _panel_tickets_impl():
    with db() as conn:
        return [row_to_dict(r) for r in conn.execute("SELECT * FROM sync_tickets ORDER BY id DESC").fetchall()]


def _panel_open_impl(body: OpenSync):
    if body.mode not in ("步进", "缓变"):
        raise HTTPException(400, "mode 只能是 步进 或 缓变")
    with db() as conn:
        device = conn.execute("SELECT * FROM devices WHERE id=?", (body.device_id,)).fetchone()
        source = conn.execute("SELECT * FROM sources WHERE id=?", (body.source_id,)).fetchone()
        if not device or not source:
            raise HTTPException(404, "设备或源钟不存在")
        if not source["reachable"]:
            raise HTTPException(409, "源钟不可达")
        open_n = conn.execute(
            "SELECT COUNT(*) AS c FROM sync_tickets WHERE device_id=? AND status='在途'",
            (body.device_id,),
        ).fetchone()["c"]
        if open_n:
            raise HTTPException(409, "该设备已有在途校时单")
        # 目标钟：本地钟按源钟偏移拉齐（源钟 offset 表示「本地相对源」的改正量）
        target = device["local_ms"] + source["offset_ms"]
        cur = conn.execute(
            """
            INSERT INTO sync_tickets(device_id, source_id, mode, status, target_ms,
                                     locked_offset_ms, opened_at, detail,
                                     origin_source_id, source_version, frozen)
            VALUES (?,?,?,?,?,?,?,?,?,0,0)
            """,
            (
                body.device_id,
                body.source_id,
                body.mode,
                "在途",
                target,
                source["offset_ms"],
                now_iso(),
                f"开单模式={body.mode}",
                body.source_id,
            ),
        )
        tid = cur.lastrowid
        conn.execute("UPDATE devices SET sync_state=? WHERE id=?", ("校时中", body.device_id))
        ticket = row_to_dict(conn.execute("SELECT * FROM sync_tickets WHERE id=?", (tid,)).fetchone())
        conn.execute(
            "INSERT INTO align_bucket(kind, ref_id, projection, at) VALUES (?,?,?,?)",
            ("校时单", tid, f"在途/{body.mode}/目标{target}/属源{body.source_id}", now_iso()),
        )
        write_audit(conn, event="开单", ticket=ticket,
                    policy=get_rules(conn)["source_down_policy"],
                    source_id=body.source_id, origin_source_id=body.source_id,
                    target_source_id=body.source_id, frozen=0, allowed=1,
                    target_ms=target, source_version=0, detail=f"开单钉源#{body.source_id}")
        return ticket


def _panel_close_impl(ticket_id: int):
    with db() as conn:
        t = conn.execute("SELECT * FROM sync_tickets WHERE id=?", (ticket_id,)).fetchone()
        if not t:
            raise HTTPException(404, "校时单不存在")
        if t["status"] != "在途":
            raise HTTPException(409, "校时单不在途")
        conn.execute(
            "UPDATE sync_tickets SET status=?, closed_at=? WHERE id=?",
            ("已收口", now_iso(), ticket_id),
        )
        conn.execute("UPDATE devices SET sync_state=? WHERE id=?", ("空闲", t["device_id"]))
        return row_to_dict(conn.execute("SELECT * FROM sync_tickets WHERE id=?", (ticket_id,)).fetchone())


def _panel_rollback_impl(ticket_id: int):
    with db() as conn:
        t = conn.execute("SELECT * FROM sync_tickets WHERE id=?", (ticket_id,)).fetchone()
        if not t:
            raise HTTPException(404, "校时单不存在")
        if t["status"] != "在途":
            raise HTTPException(409, "仅在途单可回滚")
        conn.execute(
            "UPDATE sync_tickets SET status=?, closed_at=?, detail=? WHERE id=?",
            ("已回滚", now_iso(), (t["detail"] or "") + " | 失败回滚", ticket_id),
        )
        conn.execute("UPDATE devices SET sync_state=? WHERE id=?", ("空闲", t["device_id"]))
        return row_to_dict(conn.execute("SELECT * FROM sync_tickets WHERE id=?", (ticket_id,)).fetchone())


@router.post("/校时单/{ticket_id}/解冻")
def unfreeze_ticket(ticket_id: int):
    """冻结臂的显式解冻：源恢复也不自动放行，必须人工解冻（除非钟规 auto_unfreeze 明示）。"""
    with db() as conn:
        t = conn.execute("SELECT * FROM sync_tickets WHERE id=?", (ticket_id,)).fetchone()
        if not t:
            raise HTTPException(404, "校时单不存在")
        if t["status"] != "在途":
            raise HTTPException(409, "仅在途单可解冻")
        if not t["frozen"]:
            raise HTTPException(409, "本单未冻结")
        source = conn.execute("SELECT * FROM sources WHERE id=?", (t["source_id"],)).fetchone()
        if not source or not source["reachable"]:
            raise HTTPException(409, "所属源仍不可达，不能解冻")
        conn.execute("UPDATE sync_tickets SET frozen=0, frozen_reason=NULL WHERE id=?", (ticket_id,))
        refreshed = row_to_dict(conn.execute("SELECT * FROM sync_tickets WHERE id=?", (ticket_id,)).fetchone())
        write_audit(conn, event="人工解冻", ticket=refreshed,
                    policy=get_rules(conn)["source_down_policy"],
                    source_id=refreshed["source_id"], origin_source_id=refreshed["origin_source_id"],
                    target_source_id=refreshed["source_id"], frozen=0, allowed=1,
                    target_ms=refreshed["target_ms"], source_version=refreshed["source_version"],
                    detail="显式解冻放行")
        return refreshed


class ManualSwitch(BaseModel):
    source_id: int = Field(description="切到的可达备源 id")


@router.post("/校时单/{ticket_id}/切源")
def switch_ticket_source(ticket_id: int, body: ManualSwitch):
    """手动把在途单切到另一路可达源并重锁目标（同一事务，失败回滚）。"""
    with db() as conn:
        t = conn.execute("SELECT * FROM sync_tickets WHERE id=?", (ticket_id,)).fetchone()
        if not t:
            raise HTTPException(404, "校时单不存在")
        if t["status"] != "在途":
            raise HTTPException(409, "仅在途单可切源")
        if body.source_id == t["source_id"]:
            raise HTTPException(400, "已钉在该源上")
        new_source = conn.execute("SELECT * FROM sources WHERE id=?", (body.source_id,)).fetchone()
        if not new_source:
            raise HTTPException(404, "目标源不存在")
        if not new_source["reachable"]:
            raise HTTPException(409, "目标源不可达，不能切源")
        return relock_to_source(conn, row_to_dict(t), row_to_dict(new_source),
                                policy=get_rules(conn)["source_down_policy"],
                                event="人工切源重锁", detail=f"人工切到源#{new_source['id']}")

@router.post("/校时单")
def open_ticket(body: OpenSync):
    out = _panel_open_impl(body)
    if not isinstance(out, dict):
        return out
    if out.get("错误") or out.get("ok") is False:
        return out
    with db() as _sc:
        return drop_veil.after_action(_sc, out)

@router.get("/校时单")
def list_tickets():
    out = _panel_tickets_impl()
    with db() as _sc:
        return drop_veil.overlay_overview(out, _sc)

@router.post("/校时单/{ticket_id}/收口")
def close_ticket(ticket_id: int):
    out = _panel_close_impl(ticket_id)
    if not isinstance(out, dict):
        return out
    if out.get("错误") or out.get("ok") is False:
        return out
    with db() as _sc:
        return drop_veil.after_action(_sc, out)

@router.post("/校时单/{ticket_id}/失败回滚")
def rollback_ticket(ticket_id: int):
    out = _panel_rollback_impl(ticket_id)
    if not isinstance(out, dict):
        return out
    if out.get("错误") or out.get("ok") is False:
        return out
    with db() as _sc:
        return drop_veil.after_action(_sc, out)

