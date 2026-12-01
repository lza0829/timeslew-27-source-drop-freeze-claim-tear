# 掉线分叉 / 目标属源 验证脚本

每个脚本自带独立临时库（`harness.reset_database()` 每次重置为种子状态），不读写仓库 `data/`，
跑完即弃。需要后端依赖（fastapi / httpx）。

## 运行

在仓库根目录：

```bash
python -I backend/tests/test_freeze_vs_switch.py      # 脚本一：冻结 vs 切源两口径对拍
python -I backend/tests/test_source_attribution.py    # 脚本二：目标属源对拍（四读侧互证）
python -I backend/tests/test_interleave_rollback.py   # 脚本三：置不可达与拧表交错半截 / 回滚 / 并发
```

`-I`（隔离模式）下脚本会自行把 `backend/` 加入 `sys.path`，无需设置 PYTHONPATH。

## 三个脚本对应题面夹具

| 脚本 | 覆盖夹具 |
| --- | --- |
| `test_freeze_vs_switch.py` | 仅一源掉线、双源切备源、冻结/切源两臂对拍相反、冻结后主源恢复不自动解冻（含 `auto_unfreeze=1` 反例）、步进拨表同闸门、切源后目标属源断言；另钉：掉线处置写口后源格徽章即转不可达（与冻结标记同屏）、被拒拧表不留任何记录/不返成功回执、假完成后再拧仍拒、冻单在解冻前一律不得收口（源恢复也不行）、掉线冻结独立审计行（frozen=1/allowed=0/仍属原源）、切源后原源恢复目标不回跳 |
| `test_source_attribution.py` | 校时单 source 列 × 备源旁读 × 掉线审计 × 对读屏同屏互证；审计行「放行结论 + 目标属源」同行一致；对读源格与设备校时中灯同跳；另钉：对读屏不依赖校时单页独立可见源不可达与冻结标记、未处置冻单在对读屏仍为在途未收口、审计拒绝行冻结与源不可达同屏对齐、掉线处置写口与拧表推进分开可测（单切可达不产生拧表记录） |
| `test_interleave_rollback.py` | 故障注入半截切源回滚（`TIMESLEW_FAULT=relock`）、置不可达与拧表真实并发交错、子进程独立库回滚复核；另钉：回滚后冻结水位（含 `frozen_reason`）回到掉线前、并发终态不可达与冻结同屏一致 |

`_subprocess_fault.py` 是脚本三调用的子进程辅助，不单独使用。

## 口径说明

唯一口径在钟规 `clock_rules.source_down_policy`：

- `冻结`（默认）：主源掉线即把在途单 `frozen=1`，拧表/拨表统一闸门拒绝（409），目标仍属原源；
  源恢复默认不自动解冻，须人工 `POST /api/校时单/{id}/解冻`，除非 `auto_unfreeze=1` 明示。
- `切源`：主源掉线且另有可达源时，同事务切到权重最高的可达备源并重锁目标
  （`新目标 = 当前本地钟 + 备源 offset_ms`，`source_version+1`，原源留 `origin_source_id`）；无可达备源则退回冻结。

可达性变更与在途单联动在同一个 DB 事务内，任一步失败整体回滚到变更前。
拒绝类审计与持久冻单走独立短连接落库，使其在 409 触发主事务回滚后仍可复核（业务写仍随主事务回滚）。
冻单（掉线处置未结）禁止收口：完成条不得在未处置项还亮着时回挂，须先解冻闭环再收口。
