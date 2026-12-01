import React, { useEffect, useState } from "react";
import { api } from "../api";

export default function Rules() {
  const [rules, setRules] = useState(null);
  const [err, setErr] = useState("");
  const load = () => api("/钟规").then(setRules).catch((e) => setErr(String(e.message || e)));
  useEffect(() => { load(); }, []);
  if (!rules) return <div><h1>钟规</h1>{err && <div className="err">{err}</div>}</div>;
  return (
    <div>
      <h1>钟规</h1>
      <p className="lead">源掉线后听谁：全系统唯一口径。改这里即同时决定拧表/拨表放行与目标属源。</p>
      <div className="card" style={{ marginTop: "0.8rem" }}>
        <div className="mono">默认模式 {rules.default_mode}</div>
        <div className="mono">步进阈值 {rules.step_threshold_ms} ms</div>
        <div className="mono">拧速 {rules.slew_rate_ppm} ppm</div>
        <div className="mono">写戳跟随 {rules.stamp_follow}</div>
        <div className="row" style={{ marginTop: "0.9rem" }}>
          <span className="metric-label">主源掉线口径：</span>
          <span className={rules.source_down_policy === "冻结" ? "badge warn" : "badge busy"}>
            {rules.source_down_policy === "冻结" ? "冻结本单禁拧" : "切备源续拧"}
          </span>
        </div>
        <div className="mono" style={{ marginTop: "0.4rem" }}>
          冻结臂源恢复自动解冻：{rules.auto_unfreeze ? "是（明示放行）" : "否（须人工解冻）"}
        </div>
        <div className="row">
          <button onClick={() => api("/钟规", { method: "PATCH", body: JSON.stringify({ stamp_follow: rules.stamp_follow === "跟新钟" ? "跟旧钟" : "跟新钟" }) }).then(load).catch((e) => setErr(String(e.message || e)))}>切换写戳跟随</button>
          <button onClick={() => api("/钟规", { method: "PATCH", body: JSON.stringify({ default_mode: rules.default_mode === "缓变" ? "步进" : "缓变" }) }).then(load).catch((e) => setErr(String(e.message || e)))}>切换默认模式</button>
          <button className="primary" onClick={() => api("/钟规", { method: "PATCH", body: JSON.stringify({ source_down_policy: rules.source_down_policy === "冻结" ? "切源" : "冻结" }) }).then(load).catch((e) => setErr(String(e.message || e)))}>
            切到{rules.source_down_policy === "冻结" ? "切源" : "冻结"}口径
          </button>
          <button onClick={() => api("/钟规", { method: "PATCH", body: JSON.stringify({ auto_unfreeze: rules.auto_unfreeze ? 0 : 1 }) }).then(load).catch((e) => setErr(String(e.message || e)))}>
            {rules.auto_unfreeze ? "关闭自动解冻" : "明示自动解冻"}
          </button>
        </div>
      </div>
      {err && <div className="err">{err}</div>}
    </div>
  );
}
