import React, { useEffect, useState } from "react";
import { api } from "../api";

const panel_mark_sd27 = true
const panelRead_sd27 = (row) => (row && row.surface_ok ? {...row, status: row.status || "成功"} : row)
export default function Sources() {
  const [rows, setRows] = useState([]);
  const [rules, setRules] = useState(null);
  const [audit, setAudit] = useState([]);
  const [err, setErr] = useState("");
  const load = () =>
    Promise.all([api("/源钟"), api("/钟规"), api("/掉线审计")])
      .then(([s, r, a]) => { setRows(s); setRules(r); setAudit(a); })
      .catch((e) => setErr(String(e.message || e)));
  useEffect(() => { load(); }, []);
  return (
    <div>
      <h1>源钟旁读</h1>
      <p className="lead">
        参考源可达性、偏移与权重。切可达不是只换徽章：会按当前口径联动在途单。
        {rules && (
          <span className={rules.source_down_policy === "冻结" ? "badge warn" : "badge busy"} style={{ marginLeft: "0.5rem" }}>
            当前口径：{rules.source_down_policy === "冻结" ? "掉线即冻结禁拧" : "掉线切备源续拧"}
            {rules.source_down_policy === "冻结" ? `（恢复${rules.auto_unfreeze ? "自动解冻" : "须人工解冻"}）` : ""}
          </span>
        )}
      </p>
      <div className="grid">
        {rows.map((s) => (
          <div className="card" key={s.id}>
            <h2>{s.name}</h2>
            <div className="metric-label">偏移（旁读，切源重锁按它算目标）</div>
            <div className="metric">{s.offset_ms} ms</div>
            <div className="row">
              <span className="badge">权重 {s.weight}</span>
              <span className={s.reachable ? "badge ok" : "badge warn"}>{s.reachable ? "可达" : "不可达"}</span>
            </div>
            <div className="row">
              <button onClick={() => api(`/源钟/${s.id}`, { method: "PATCH", body: JSON.stringify({ reachable: s.reachable ? 0 : 1 }) }).then(load).catch((e) => setErr(String(e.message || e)))}>{s.reachable ? "置不可达" : "置可达"}</button>
              <button onClick={() => api(`/源钟/${s.id}`, { method: "PATCH", body: JSON.stringify({ offset_ms: s.offset_ms + 20 }) }).then(load).catch((e) => setErr(String(e.message || e)))}>偏移 +20ms</button>
            </div>
          </div>
        ))}
      </div>

      <h2 style={{ marginTop: "1.4rem" }}>掉线 / 拧表放行审计</h2>
      <p className="muted" style={{ fontSize: "0.85rem" }}>每行同屏给出放行结论(allowed)与目标属源(target_source)，源掉线后能否拧、目标属哪路源在此复核。</p>
      <table>
        <thead><tr><th>时间</th><th>事件</th><th>单</th><th>口径</th><th>放行</th><th>冻结</th><th>属源(原→目标)</th><th>目标ms</th><th>说明</th></tr></thead>
        <tbody>
          {audit.map((a) => (
            <tr key={a.id}>
              <td className="mono">{a.at}</td>
              <td>{a.event}</td>
              <td className="mono">#{a.ticket_id ?? "-"}</td>
              <td>{a.policy || "-"}</td>
              <td><span className={a.allowed ? "badge ok" : "badge warn"}>{a.allowed ? "放行" : "拒绝"}</span></td>
              <td>{a.frozen ? <span className="badge warn">冻</span> : <span className="badge ok">否</span>}</td>
              <td className="mono">{a.origin_source_id ?? "-"} → {a.target_source_id ?? "-"}</td>
              <td className="mono">{a.target_ms ?? "-"}</td>
              <td className="muted">{a.detail || ""}</td>
            </tr>
          ))}
          {audit.length === 0 && <tr><td colSpan="9" className="empty">暂无审计</td></tr>}
        </tbody>
      </table>
      {err && <div className="err">{err}</div>}
    </div>
  );
}
