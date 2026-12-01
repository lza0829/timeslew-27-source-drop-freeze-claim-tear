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
                     set_reachable, slew, source, step, ticket)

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
    # 掉线审计单独留一行冻结：处置事件与冻结标记对到同一条，不靠绿回执
    audit = get(c, "/掉线审计")
    freeze_row = next(
        (a for a in audit if a["event"] == "源掉线冻结" and a["ticket_id"] == tid), None
    )
    check("冻结-审计留掉线冻结行", freeze_row is not None, "")
    if freeze_row:
        check("冻结-审计行 frozen=1/allowed=0",
              freeze_row["frozen"] == 1 and freeze_row["allowed"] == 0, "")
        check("冻结-审计行目标属源仍是原源",
              freeze_row["target_source_id"] == MAIN and freeze_row["origin_source_id"] == MAIN,
              f"target_source_id={freeze_row['target_source_id']}")
    # 处置回执（PATCH 200）出现后先读冻结标记与源可达：两者必须在同屏一致，
    # 不允许源格仍显示可达（假绿）而票据已冻
    check("冻结-源格徽章已转不可达", source(c, MAIN)["reachable"] == 0,
          f"reachable={source(c, MAIN)['reachable']}")
    check("冻结-目标仍属原源", t1["source_id"] == MAIN and t1["origin_source_id"] == MAIN,
          f"source_id={t1['source_id']}")
    check("冻结-目标值未被改写", t1["target_ms"] == original_target,
          f"target={t1['target_ms']} vs {original_target}")

    r = slew(c, tid)
    check("冻结-下一步拧必须失败", r.status_code == 409, f"status={r.status_code}")
    check("冻结-拧被拒不返回成功回执",
          r.status_code != 200 and "成功" not in r.text and "完成" not in r.text, "")
    # 假完成条不存在时再拧一步：仍必须拒绝，口径不随次数松动
    check("冻结-假完成后再拧仍拒", slew(c, tid).status_code == 409, "")
    t2 = ticket(c, tid)
    check("冻结-拧失败后仍属原源", t2["source_id"] == MAIN, f"source_id={t2['source_id']}")
    # 失败的一拧不得留下任何拧表记录（假完成条无落库）
    slew_rows = get(c, "/拧表")
    check("冻结-被拒拧表不留记录", all(row["ticket_id"] != tid for row in slew_rows),
          f"rows={len([x for x in slew_rows if x['ticket_id'] == tid])}")
    # 未处置项（冻单）还在时，票据不能被冒充已处置/收口
    rc = c.post(f"/api/校时单/{tid}/收口")
    check("冻结-冻单不得收口冒充完成", rc.status_code == 409, f"status={rc.status_code}")
    check("冻结-收口被拒后仍在途冻结",
          ticket(c, tid)["status"] == "在途" and ticket(c, tid)["frozen"] == 1, "")

    # 主源恢复：默认不自动解冻，仍禁拧
    set_reachable(c, MAIN, 1)
    t3 = ticket(c, tid)
    check("冻结-源恢复不自动解冻", t3["frozen"] == 1, f"frozen={t3['frozen']}")
    check("冻结-源恢复后拧仍拒", slew(c, tid).status_code == 409, "")
    # 源恢复但仍冻着时，收口依旧不允许——完成条不能在未处置项未结时回挂
    rc2 = c.post(f"/api/校时单/{tid}/收口")
    check("冻结-恢复未解冻前仍不得收口", rc2.status_code == 409, f"status={rc2.status_code}")

    # 显式解冻后放行，属源仍是原源
    ru = c.post(f"/api/校时单/{tid}/解冻")
    check("冻结-显式解冻成功", ru.status_code == 200 and ru.json()["frozen"] == 0, f"status={ru.status_code}")
    check("冻结-解冻后拧放行且属原源",
          slew(c, tid).status_code == 200 and ticket(c, tid)["source_id"] == MAIN, "")
    # 处置闭环（解冻）后才允许收口，且收口状态真实为已收口
    rc3 = c.post(f"/api/校时单/{tid}/收口")
    check("冻结-解冻后收口成功", rc3.status_code == 200 and rc3.json()["status"] == "已收口",
          f"status={rc3.status_code}")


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

    # 原主源恢复：票据不得跟着活源跳回，目标仍锁备源，处置才算落地
    set_reachable(c, MAIN, 1)
    t3 = ticket(c, tid)
    check("切源-原源恢复不回挂主源", t3["source_id"] == BACKUP, f"source_id={t3['source_id']}")
    check("切源-原源恢复目标不漂移", t3["target_ms"] == expected_target, f"target={t3['target_ms']}")
    check("切源-原源恢复后仍可拧", slew(c, tid).status_code == 200, "")
    check("切源-恢复后目标列仍属备源", ticket(c, tid)["source_id"] == BACKUP, "")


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
