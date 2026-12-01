"""脚本二：目标属源对拍——跨「校时单 source 列 / 备源旁读 / 掉线审计 / 对读屏」互证。

不变量：主源掉线后，「下一步拧是否放行、目标属哪路源」只能有一种口径。
本脚本在切源口径下断言同一事实在四个读侧完全一致；并翻审计行确认
「拧表放行结论」与「目标属源」在同一行内同屏一致、可复核。

运行：python -I backend/tests/test_source_attribution.py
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


def main() -> int:
    c = fresh_client()
    set_policy(c, "切源")
    t = open_ticket(c, source_id=MAIN, mode="缓变")
    tid = t["id"]
    local_before = next(d for d in get(c, "/设备") if d["id"] == 1)["local_ms"]

    set_reachable(c, MAIN, 0)
    t1 = ticket(c, tid)
    backup = source(c, BACKUP)
    expected_target = local_before + backup["offset_ms"]

    # 1) 校时单 source 列
    check("校时单-source 列属备源", t1["source_id"] == BACKUP, f"source_id={t1['source_id']}")
    check("校时单-目标列=本地+备源旁读", t1["target_ms"] == expected_target,
          f"{t1['target_ms']} == {local_before}+{backup['offset_ms']}")

    # 2) 备源旁读（源钟页）可达且偏移与重锁所用一致
    check("备源旁读-备源可达", backup["reachable"] == 1, "")
    check("备源旁读-locked_offset 与备源偏移一致",
          t1["locked_offset_ms"] == backup["offset_ms"],
          f"{t1['locked_offset_ms']} vs {backup['offset_ms']}")

    # 3) 拧表推进后再对拍一次
    r = slew(c, tid)
    check("拧表-切源后放行", r.status_code == 200, f"status={r.status_code}")
    t2 = ticket(c, tid)
    check("拧表后-属源仍是备源", t2["source_id"] == BACKUP, f"source_id={t2['source_id']}")
    check("拧表后-目标未漂移", t2["target_ms"] == expected_target, f"target={t2['target_ms']}")

    # 4) 对读屏（/对读）里同一张单的 source/目标与校时单页一致
    align = get(c, "/对读")
    align_ticket = next(x for x in align["校时单"] if x["id"] == tid)
    check("对读屏-票据属源一致", align_ticket["source_id"] == BACKUP,
          f"align.source_id={align_ticket['source_id']}")
    check("对读屏-票据目标一致", align_ticket["target_ms"] == expected_target, "")
    align_backup = next(s for s in align["源钟"] if s["id"] == BACKUP)
    check("对读屏-源格备源可达徽章", align_backup["reachable"] == 1, "")
    align_main = next(s for s in align["源钟"] if s["id"] == MAIN)
    check("对读屏-源格主源不可达徽章", align_main["reachable"] == 0, "")
    # 设备「校时中」灯与在途单同跳
    dev = next(d for d in align["设备"] if d["id"] == 1)
    check("对读屏-设备校时中灯仍亮", dev["sync_state"] == "校时中", f"state={dev['sync_state']}")

    # 5) 掉线审计：切源重锁行 + 拧表放行行，放行结论与目标属源同屏一致
    audit = get(c, "/掉线审计")
    relock = next(a for a in audit if a["event"] == "源掉线切源重锁" and a["ticket_id"] == tid)
    check("审计-切源重锁行 allowed=1", relock["allowed"] == 1, "")
    check("审计-切源重锁行 target_source 属备源", relock["target_source_id"] == BACKUP,
          f"target_source_id={relock['target_source_id']}")
    check("审计-切源重锁行目标值对得上", relock["target_ms"] == expected_target, "")
    check("审计-切源重锁行留原始源", relock["origin_source_id"] == MAIN, "")

    gate = next(a for a in audit if a["event"] == "拧表放行" and a["ticket_id"] == tid)
    check("审计-拧表放行结论=放行", gate["allowed"] == 1 and gate["frozen"] == 0, "")
    check("审计-放行行目标属源=备源", gate["target_source_id"] == BACKUP,
          f"target_source_id={gate['target_source_id']}")

    # 反向口径：冻结臂审计行必须 allowed=0 且属原源，证明两口径对拍相反
    c2 = fresh_client()
    set_policy(c2, "冻结")
    tb = open_ticket(c2, source_id=MAIN, mode="缓变")
    tbid = tb["id"]
    set_reachable(c2, MAIN, 0)
    c2.post(f"/api/拧表/{tbid}", json={"apply_ms": 500})
    # 对读屏独立复核（不依赖校时单页）：源格不可达与票据冻结同屏对齐
    align2 = get(c2, "/对读")
    align_main2 = next(s for s in align2["源钟"] if s["id"] == MAIN)
    align_tb = next(x for x in align2["校时单"] if x["id"] == tbid)
    check("对读屏-源格独立显示主源不可达", align_main2["reachable"] == 0, "")
    check("对读屏-冻单独立显示冻结标记", align_tb["frozen"] == 1, f"frozen={align_tb['frozen']}")
    check("对读屏-不可达与冻结同屏一致",
          align_main2["reachable"] == 0 and align_tb["frozen"] == 1, "")
    # 未处置项还亮着时，对读源格不能自称已处置齐：冻单仍属在途，没有任何成功收口
    check("对读屏-未处置项仍在途未收口", align_tb["status"] == "在途", f"status={align_tb['status']}")
    audit2 = get(c2, "/掉线审计")
    deny = next(a for a in audit2 if a["event"] == "拧表拒绝" and a["ticket_id"] == tbid)
    check("对拍-冻结臂拧表拒绝 allowed=0", deny["allowed"] == 0 and deny["frozen"] == 1, "")
    check("对拍-冻结臂拒绝行仍属原源", deny["target_source_id"] == MAIN,
          f"target_source_id={deny['target_source_id']}")
    # 审计翻到处置行时，冻结标记与源可达口径同屏：拒绝行 frozen=1 且对应源确为不可达
    check("审计-拒绝行冻结与源不可达同屏对齐",
          deny["frozen"] == 1 and align_main2["reachable"] == 0, "")
    # 掉线处置写口（PATCH 源钟）与拧表推进分开可测：单独打写口只改可达/冻结，不产生拧表记录
    slew_before = len(get(c2, "/拧表"))
    set_reachable(c2, BACKUP, 0)
    set_reachable(c2, BACKUP, 1)
    check("写口-单切可达不产生拧表记录", len(get(c2, "/拧表")) == slew_before, "")

    width = max(len(n) for n, _, _ in results)
    failed = 0
    for name, ok, detail in results:
        print(f"[{PASS if ok else FAIL}] {name.ljust(width)}  {detail}")
        failed += 0 if ok else 1
    print(f"\n共 {len(results)} 项，失败 {failed} 项")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
