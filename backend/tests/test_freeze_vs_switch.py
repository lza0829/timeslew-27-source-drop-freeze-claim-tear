"""脚本一：掉线后「冻结」与「切源」两口径对照（同一夹具，断言相反）。

夹具：在途校时单（缓变，钉主源#1），另有可达备源#2；把主源#1 置不可达后再点拧表。
  冻结臂：下一步拧必须失败(409)，且目标仍属原源(source_id==1)，票据 frozen==1。
  切源臂：下一步拧必须可推进(200)，且 source/target 已属新源(source_id==2)。
另压：冻结臂主源恢复不自动解冻（除非 auto_unfreeze 明示）；切源臂新 target 与备源旁读同屏可核。

运行：python -I backend/tests/test_freeze_vs_switch.py
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from harness import (FAIL, PASS, fresh_client, get, open_ticket, set_policy,
                     set_reachable, slew, source, ticket)

MAIN, BACKUP = 1, 2
results: list[tuple[str, bool, str]] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    results.append((name, bool(cond), detail))


def freeze_arm() -> None:
    c = fresh_client()
    set_policy(c, "冻结", auto_unfreeze=0)
    t = open_ticket(c, source_id=MAIN, mode="缓变")
    tid, original_target = t["id"], t["target_ms"]

    set_reachable(c, MAIN, 0)
    t1 = ticket(c, tid)
    check("冻结-掉线后票据冻结", t1["frozen"] == 1, f"frozen={t1['frozen']}")
    check("冻结-目标仍属原源", t1["source_id"] == MAIN and t1["origin_source_id"] == MAIN,
          f"source_id={t1['source_id']}")
    check("冻结-目标值未被改写", t1["target_ms"] == original_target,
          f"target={t1['target_ms']} vs {original_target}")

    r = slew(c, tid)
    check("冻结-下一步拧必须失败", r.status_code == 409, f"status={r.status_code}")
    t2 = ticket(c, tid)
    check("冻结-拧失败后仍属原源", t2["source_id"] == MAIN, f"source_id={t2['source_id']}")

    # 主源恢复：默认不自动解冻，仍禁拧
    set_reachable(c, MAIN, 1)
    t3 = ticket(c, tid)
    check("冻结-源恢复不自动解冻", t3["frozen"] == 1, f"frozen={t3['frozen']}")
    check("冻结-源恢复后拧仍拒", slew(c, tid).status_code == 409, "")

    # 显式解冻后放行，属源仍是原源
    ru = c.post(f"/api/校时单/{tid}/解冻")
    check("冻结-显式解冻成功", ru.status_code == 200 and ru.json()["frozen"] == 0, f"status={ru.status_code}")
    check("冻结-解冻后拧放行且属原源",
          slew(c, tid).status_code == 200 and ticket(c, tid)["source_id"] == MAIN, "")


def freeze_arm_auto_unfreeze() -> None:
    """口径明示 auto_unfreeze=1 时，源恢复才允许自动解冻。"""
    c = fresh_client()
    set_policy(c, "冻结", auto_unfreeze=1)
    t = open_ticket(c, source_id=MAIN, mode="缓变")
    tid = t["id"]
    set_reachable(c, MAIN, 0)
    check("自动解冻-掉线仍先冻结", ticket(c, tid)["frozen"] == 1, "")
    set_reachable(c, MAIN, 1)
    t2 = ticket(c, tid)
    check("自动解冻-明示后源恢复自动解冻", t2["frozen"] == 0, f"frozen={t2['frozen']}")
    check("自动解冻-恢复后拧放行", slew(c, tid).status_code == 200, "")


def switch_arm() -> None:
    c = fresh_client()
    set_policy(c, "切源")
    t = open_ticket(c, source_id=MAIN, mode="缓变")
    tid = t["id"]
    local_before = next(d for d in get(c, "/设备") if d["id"] == 1)["local_ms"]
    backup = source(c, BACKUP)

    set_reachable(c, MAIN, 0)
    t1 = ticket(c, tid)
    check("切源-掉线后不冻结", t1["frozen"] == 0, f"frozen={t1['frozen']}")
    check("切源-票据改属备源", t1["source_id"] == BACKUP, f"source_id={t1['source_id']}")
    check("切源-原始属源留痕", t1["origin_source_id"] == MAIN,
          f"origin={t1['origin_source_id']}")
    check("切源-属源版本递增", t1["source_version"] == 1, f"ver={t1['source_version']}")

    # 新 target 必须与备源旁读（offset_ms）同屏可核：target = 当前本地钟 + 备源偏移
    expected_target = local_before + backup["offset_ms"]
    check("切源-新目标按备源旁读重锁", t1["target_ms"] == expected_target,
          f"target={t1['target_ms']} vs 本地{local_before}+备偏移{backup['offset_ms']}={expected_target}")

    r = slew(c, tid)
    check("切源-下一步拧必须可推进", r.status_code == 200, f"status={r.status_code}")
    t2 = ticket(c, tid)
    check("切源-拧后 source/target 仍属新源",
          t2["source_id"] == BACKUP and t2["target_ms"] == expected_target,
          f"source_id={t2['source_id']} target={t2['target_ms']}")


def step_arm() -> None:
    """拨表（步进）与拧表同一闸门、同一口径。"""
    c = fresh_client()
    set_policy(c, "冻结")
    t = open_ticket(c, source_id=MAIN, mode="步进")
    tid = t["id"]
    set_reachable(c, MAIN, 0)
    r = c.post(f"/api/拨表/{tid}")
    check("冻结-步进拨表同样拒绝", r.status_code == 409, f"status={r.status_code}")
    check("冻结-拨表拒绝后属原源", ticket(c, tid)["source_id"] == MAIN, "")


def main() -> int:
    freeze_arm()
    freeze_arm_auto_unfreeze()
    switch_arm()
    step_arm()
    width = max(len(n) for n, _, _ in results)
    failed = 0
    for name, ok, detail in results:
        flag = PASS if ok else FAIL
        print(f"[{flag}] {name.ljust(width)}  {detail}")
        failed += 0 if ok else 1
    print(f"\n共 {len(results)} 项，失败 {failed} 项")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
