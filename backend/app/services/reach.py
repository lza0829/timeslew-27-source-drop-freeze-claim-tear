"""源可达性与在途校时单的联动策略：全系统唯一口径所在。

口径由 clock_rules.source_down_policy 决定（听钟规）：
- 冻结：主源掉线即把在途单冻住，拧表/拨表一律拒绝；源恢复默认不自动解冻。
- 切源：主源掉线且另有可达源时，在同一事务内切到权重最高的可达备源并重锁目标。

任何写操作都在调用方的 db() 事务内完成，抛错即由 db() 整体回滚到变更前。
"""
from __future__ import annotations

import os

from fastapi import HTTPException

from app.db import connect
from app.services.common import now_iso, row_to_dict

POLICY_FREEZE = "冻结"
POLICY_SWITCH = "切源"

# 测试用故障注入：环境变量 TIMESLEW_FAULT=relock 时，切源重锁写一半抛错，验证事务回滚
FAULT_MODE: str | None = None


def _fault() -> str | None:
    return os.environ.get("TIMESLEW_FAULT") or FAULT_MODE


def get_rules(conn) -> dict:
    return row_to_dict(conn.execute("SELECT * FROM clock_rules WHERE id=1").fetchone())


def write_audit(conn, *, event, ticket=None, device_id=None, policy=None,
                source_id=None, origin_source_id=None, target_source_id=None,
                frozen=0, allowed=0, target_ms=None, source_version=0, detail="") -> None:
    conn.execute(
        """
        INSERT INTO reach_audit(at, ticket_id, device_id, event, policy, source_id,
                                origin_source_id, target_source_id, frozen, allowed,
                                target_ms, source_version, detail)
        VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)
        """,
        (now_iso(), ticket["id"] if ticket else None,
         (ticket["device_id"] if ticket else device_id), event, policy, source_id,
         origin_source_id, target_source_id, int(bool(frozen)), int(bool(allowed)),
         target_ms, source_version, detail),
    )


def write_audit_durable(**kwargs) -> None:
    """拒绝类审计：用独立短连接落库，使其在主事务因 409 回滚后仍可复核。

    业务写（拧表/拨表/切源）仍随主事务一起回滚，只保留只读审计痕，保证 fail-closed。
    """
    kwargs.setdefault("event", "")
    conn = connect()
    try:
        write_audit(conn, **kwargs)
        conn.commit()
    finally:
        conn.close()


def durable_freeze(ticket: dict, *, reason: str, policy: str, event: str) -> None:
    """闸门拒绝时把票据冻住并留审计，独立短事务提交，不随主事务的 409 回滚。

    主事务里的拧表/拨表业务写仍整体回滚；这里只持久化「冻结状态 + 拒绝审计」，
    使掉线后禁拧的口径在票据与审计两侧都能复核。
    """
    conn = connect()
    try:
        conn.execute(
            "UPDATE sync_tickets SET frozen=1, frozen_reason=? WHERE id=?",
            (reason, ticket["id"]),
        )
        refreshed = row_to_dict(conn.execute(
            "SELECT * FROM sync_tickets WHERE id=?", (ticket["id"],)
        ).fetchone())
        write_audit(conn, event=event, ticket=refreshed, policy=policy,
                    source_id=refreshed["source_id"], origin_source_id=refreshed["origin_source_id"],
                    target_source_id=refreshed["source_id"], frozen=1, allowed=0,
                    target_ms=refreshed["target_ms"], source_version=refreshed["source_version"],
                    detail=reason)
        conn.commit()
    finally:
        conn.close()


def pick_backup_source(conn, exclude_id: int) -> dict | None:
    """选权重最高的可达备源；同权取 id 小者，保证选择确定。"""
    row = conn.execute(
        "SELECT * FROM sources WHERE id != ? AND reachable = 1 ORDER BY weight DESC, id ASC LIMIT 1",
        (exclude_id,),
    ).fetchone()
    return row_to_dict(row) if row else None


def relock_to_source(conn, ticket: dict, new_source: dict, *, event: str, policy: str, detail="") -> dict:
    """把在途单重锁到另一路可达源：目标按当前本地钟与新源偏移重算，属源版本 +1。"""
    device = conn.execute("SELECT * FROM devices WHERE id=?", (ticket["device_id"],)).fetchone()
    new_target = device["local_ms"] + new_source["offset_ms"]
    new_version = ticket["source_version"] + 1
    conn.execute(
        """
        UPDATE sync_tickets
        SET source_id=?, target_ms=?, locked_offset_ms=?, source_version=?, frozen=0, frozen_reason=NULL
        WHERE id=?
        """,
        (new_source["id"], new_target, new_source["offset_ms"], new_version, ticket["id"]),
    )
    if _fault() == "relock":
        raise RuntimeError("故障注入：切源重锁写一半失败")
    refreshed = row_to_dict(conn.execute("SELECT * FROM sync_tickets WHERE id=?", (ticket["id"],)).fetchone())
    write_audit(
        conn, event=event, ticket=refreshed, policy=policy,
        source_id=new_source["id"], origin_source_id=refreshed["origin_source_id"],
        target_source_id=new_source["id"], frozen=0, allowed=1,
        target_ms=new_target, source_version=new_version,
        detail=detail or f"重锁到源#{new_source['id']}({new_source['name']}) 目标={new_target}",
    )
    return refreshed


def freeze_ticket(conn, ticket: dict, *, reason: str, policy: str, event: str) -> dict:
    conn.execute(
        "UPDATE sync_tickets SET frozen=1, frozen_reason=? WHERE id=?",
        (reason, ticket["id"]),
    )
    refreshed = row_to_dict(conn.execute("SELECT * FROM sync_tickets WHERE id=?", (ticket["id"],)).fetchone())
    write_audit(
        conn, event=event, ticket=refreshed, policy=policy,
        source_id=refreshed["source_id"], origin_source_id=refreshed["origin_source_id"],
        target_source_id=refreshed["source_id"], frozen=1, allowed=0,
        target_ms=refreshed["target_ms"], source_version=refreshed["source_version"], detail=reason,
    )
    return refreshed


def handle_source_down(conn, source_id: int) -> None:
    """源被置为不可达时，对所有钉在该源上的在途单按统一口径联动（同一事务内）。"""
    rules = get_rules(conn)
    policy = rules["source_down_policy"]
    tickets = conn.execute(
        "SELECT * FROM sync_tickets WHERE source_id=? AND status='在途'", (source_id,)
    ).fetchall()
    for raw in tickets:
        ticket = row_to_dict(raw)
        if policy == POLICY_SWITCH:
            backup = pick_backup_source(conn, source_id)
            if backup is None:
                freeze_ticket(conn, ticket, reason="主源掉线且无可达备源",
                              policy=policy, event="源掉线无备源冻结")
            else:
                relock_to_source(conn, ticket, backup, policy=policy, event="源掉线切源重锁")
        else:
            freeze_ticket(conn, ticket, reason="主源掉线，冻结口径禁拧",
                          policy=policy, event="源掉线冻结")


def handle_source_up(conn, source_id: int) -> None:
    """源恢复可达时的解冻规则：默认不自动解冻，除非钟规 auto_unfreeze 明示。"""
    rules = get_rules(conn)
    policy = rules["source_down_policy"]
    tickets = conn.execute(
        "SELECT * FROM sync_tickets WHERE source_id=? AND status='在途' AND frozen=1",
        (source_id,),
    ).fetchall()
    for raw in tickets:
        ticket = row_to_dict(raw)
        if rules["auto_unfreeze"]:
            conn.execute("UPDATE sync_tickets SET frozen=0, frozen_reason=NULL WHERE id=?", (ticket["id"],))
            refreshed = row_to_dict(conn.execute("SELECT * FROM sync_tickets WHERE id=?", (ticket["id"],)).fetchone())
            write_audit(conn, event="源恢复自动解冻", ticket=refreshed, policy=policy,
                        source_id=source_id, origin_source_id=refreshed["origin_source_id"],
                        target_source_id=source_id, frozen=0, allowed=1,
                        target_ms=refreshed["target_ms"], source_version=refreshed["source_version"],
                        detail="钟规明示自动解冻")
        else:
            write_audit(conn, event="源恢复保持冻结", ticket=ticket, policy=policy,
                        source_id=source_id, origin_source_id=ticket["origin_source_id"],
                        target_source_id=source_id, frozen=1, allowed=0,
                        target_ms=ticket["target_ms"], source_version=ticket["source_version"],
                        detail="源已恢复，但须显式解冻")


def gate_ticket(conn, ticket: dict, *, action: str) -> dict:
    """拧表/拨表前的统一放行闸门，返回最新票据；不放行则抛 409。

    放行结论与目标属源写同一条审计，保证审计行内两者同屏一致、可复核。
    拒绝时主事务回滚（无任何业务副作用），另用独立连接留一条持久拒绝审计。
    """
    rules = get_rules(conn)
    policy = rules["source_down_policy"]
    event_ok = "拧表放行" if action == "拧表" else "拨表放行"
    event_deny = "拧表拒绝" if action == "拧表" else "拨表拒绝"

    if ticket["frozen"]:
        reason = ticket.get("frozen_reason") or "票据已冻结"
        write_audit_durable(event=event_deny, ticket=ticket, policy=policy,
                            source_id=ticket["source_id"], origin_source_id=ticket["origin_source_id"],
                            target_source_id=ticket["source_id"], frozen=1, allowed=0,
                            target_ms=ticket["target_ms"], source_version=ticket["source_version"],
                            detail=reason)
        raise HTTPException(409, f"校时单已冻结：{reason}，{action}不放行")

    source = conn.execute("SELECT * FROM sources WHERE id=?", (ticket["source_id"],)).fetchone()
    if not source or not source["reachable"]:
        if policy == POLICY_SWITCH:
            backup = pick_backup_source(conn, ticket["source_id"])
            if backup is not None:
                ticket = relock_to_source(conn, ticket, backup, policy=policy,
                                          event=f"{action}前补切源")
                write_audit(conn, event=event_ok, ticket=ticket, policy=policy,
                            source_id=ticket["source_id"], origin_source_id=ticket["origin_source_id"],
                            target_source_id=ticket["source_id"], frozen=0, allowed=1,
                            target_ms=ticket["target_ms"], source_version=ticket["source_version"])
                return ticket
        # 冻结口径或切源口径但无备源：持久冻单 + 拒绝审计，主事务业务写随 409 回滚
        durable_freeze(ticket, reason="所属源不可达", policy=policy, event=event_deny)
        raise HTTPException(409, f"所属源不可达，{action}不放行")

    write_audit(conn, event=event_ok, ticket=ticket, policy=policy,
                source_id=ticket["source_id"], origin_source_id=ticket["origin_source_id"],
                target_source_id=ticket["source_id"], frozen=0, allowed=1,
                target_ms=ticket["target_ms"], source_version=ticket["source_version"])
    return ticket
