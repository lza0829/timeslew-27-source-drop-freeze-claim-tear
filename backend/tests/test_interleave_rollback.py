"""脚本三：置不可达与拧表交错半截——事务回滚与并发互斥。

覆盖两类「做到一半失败」：
A. 故障注入（TIMESLEW_FAULT=relock）：切源重锁写一半抛错，源可达变更与在途单
   联动必须整体回到变更前（源仍可达、票据仍属原源、目标/版本不变），随后拧表照常放行。
B. 真实并发：置不可达与拧表两请求交错，SQLite 写事务串行化，不允许出现
   「源已掉线但拧表仍按旧源放行」或「半截脏目标」。无论谁先谁后，终态只能有一种口径。

运行：python -I backend/tests/test_interleave_rollback.py
"""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import threading

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from harness import (FAIL, PASS, fresh_client, get, open_ticket, set_policy,
                     set_reachable, slew, source, ticket)

MAIN, BACKUP = 1, 2
results: list[tuple[str, bool, str]] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    results.append((name, bool(cond), detail))


def part_a_rollback() -> None:
    """同进程内打开故障注入，验证半截切源回滚。"""
    os.environ["TIMESLEW_FAULT"] = "relock"
    try:
        c = fresh_client(raise_server_exceptions=False)
        set_policy(c, "切源")
        t = open_ticket(c, source_id=MAIN, mode="缓变")
        tid = t["id"]
        before_src, before_t = source(c, MAIN), ticket(c, tid)

        r = set_reachable(c, MAIN, 0)
        check("A-半截切源请求报错(500)", r.status_code == 500, f"status={r.status_code}")

        after_src, after_t = source(c, MAIN), ticket(c, tid)
        check("A-源可达性回到变更前", after_src["reachable"] == before_src["reachable"] == 1,
              f"reachable={after_src['reachable']}")
        check("A-票据仍属原源", after_t["source_id"] == MAIN, f"source_id={after_t['source_id']}")
        check("A-目标值未脏", after_t["target_ms"] == before_t["target_ms"],
              f"{after_t['target_ms']} vs {before_t['target_ms']}")
        check("A-属源版本未自增", after_t["source_version"] == 0, f"ver={after_t['source_version']}")
        check("A-未留半截冻结", after_t["frozen"] == 0, f"frozen={after_t['frozen']}")
        # 冻结水位半截再对一次：回滚后冻结水位必须与掉线前完全一致（含 frozen_reason）
        check("A-冻结水位回到掉线前",
              after_t["frozen"] == before_t["frozen"] == 0
              and after_t["frozen_reason"] == before_t["frozen_reason"] is None,
              f"frozen={after_t['frozen']} reason={after_t['frozen_reason']}")
        # 没有脏审计切源成功行
        audit = get(c, "/掉线审计")
        dirty = [a for a in audit if a["event"] == "源掉线切源重锁" and a["ticket_id"] == tid]
        check("A-无半截切源成功审计", not dirty, f"dirty_rows={len(dirty)}")
        # 回退后拧表仍放行（源仍可达）
        check("A-回退后拧表放行", slew(c, tid).status_code == 200, "")
    finally:
        os.environ.pop("TIMESLEW_FAULT", None)


def part_b_concurrent() -> None:
    """并发交错：置不可达 PATCH 与拧表 POST 同时打，验证终态口径唯一、无脏目标。"""
    c = fresh_client()
    set_policy(c, "冻结")  # 冻结口径下终态最好断言：掉线后拧必拒
    t = open_ticket(c, source_id=MAIN, mode="缓变")
    tid = t["id"]
    original_target = t["target_ms"]

    outcomes: list[str] = []
    barrier = threading.Barrier(2)

    def do_down() -> None:
        barrier.wait()
        r = set_reachable(c, MAIN, 0)
        outcomes.append(f"down:{r.status_code}")

    def do_slew() -> None:
        barrier.wait()
        r = slew(c, tid)
        outcomes.append(f"slew:{r.status_code}")

    th = [threading.Thread(target=do_down), threading.Thread(target=do_slew)]
    for x in th:
        x.start()
    for x in th:
        x.join()

    final_src = source(c, MAIN)
    final_t = ticket(c, tid)
    check("B-终态主源不可达", final_src["reachable"] == 0, f"reachable={final_src['reachable']}")
    check("B-票据已冻结", final_t["frozen"] == 1, f"frozen={final_t['frozen']}")
    # 可达列与冻结标记同屏对齐：不可达 ⇔ 已冻结，不允许只亮一边
    check("B-不可达与冻结同屏一致",
          final_src["reachable"] == 0 and final_t["frozen"] == 1, "")
    check("B-目标未被脏写", final_t["target_ms"] == original_target,
          f"{final_t['target_ms']} vs {original_target}")
    check("B-仍属原源", final_t["source_id"] == MAIN, f"source_id={final_t['source_id']}")

    # 再补一发拧表：必须稳定拒绝（口径唯一，不受之前并发顺序影响）
    check("B-并发后再拧必拒", slew(c, tid).status_code == 409, "")
    check("B-两请求都有确定结果", len(outcomes) == 2 and all(o.split(":")[1] for o in outcomes),
          str(outcomes))


def part_c_subprocess_isolation() -> None:
    """子进程带故障环境变量独立跑一遍，确认 env 注入路径在真实进程同样回滚。"""
    db_path = tempfile.mktemp(prefix="timeslew-sub-", suffix=".db")
    script = os.path.join(os.path.dirname(__file__), "_subprocess_fault.py")
    env = dict(os.environ, TIMESLEW_DB=db_path, TIMESLEW_FAULT="relock", PYTHONPATH="")
    proc = subprocess.run([sys.executable, "-I", script], capture_output=True, text=True, env=env)
    ok = proc.returncode == 0
    check("C-子进程故障回滚退出码0", ok, proc.stdout.strip().splitlines()[-1] if proc.stdout else proc.stderr[-200:])


def main() -> int:
    part_a_rollback()
    part_b_concurrent()
    part_c_subprocess_isolation()
    width = max(len(n) for n, _, _ in results)
    failed = 0
    for name, ok, detail in results:
        print(f"[{PASS if ok else FAIL}] {name.ljust(width)}  {detail}")
        failed += 0 if ok else 1
    print(f"\n共 {len(results)} 项，失败 {failed} 项")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
