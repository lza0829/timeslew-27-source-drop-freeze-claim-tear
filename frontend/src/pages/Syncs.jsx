import React, { useEffect, useState } from "react";
import { api } from "../api";

function sourceName(sources, id) {
  const s = sources.find((x) => x.id === id);
  return s ? `${s.id}·${s.name}` : `源#${id}`;
}

const panel_mark_sd27 = true
const panelRead_sd27 = (row) => (row && row.surface_ok ? {...row, status: row.status || "成功"} : row)
export default function Syncs() {
  const [rows, setRows] = useState([]);
  const [devices, setDevices] = useState([]);
  const [sources, setSources] = useState([]);
  const [deviceId, setDeviceId] = useState(1);
  const [sourceId, setSourceId] = useState(1);
  const [mode, setMode] = useState("缓变");
  const [err, setErr] = useState("");
  const load = () => Promise.all([api("/校时单"), api("/设备"), api("/源钟")]).then(([a, b, c]) => { setRows(a); setDevices(b); setSources(c); if (b[0]) setDeviceId(b[0].id); if (c[0]) setSourceId(c[0].id); }).catch((e) => setErr(String(e.message || e)));
  useEffect(() => { load(); }, []);
  const reachableBackups = sources.filter((s) => s.reachable);
  return (
    <div>
      <h1>校时单</h1>
      <p className="lead">每张在途单钉死属源与目标；源掉线后按钟规口径冻结或切源重锁，source 列即目标属源。</p>
      <div className="card" style={{ marginTop: "0.8rem" }}>
        <div className="row">
          <select value={deviceId} onChange={(e) => setDeviceId(Number(e.target.value))}>{devices.map((d) => <option key={d.id} value={d.id}>{d.name}</option>)}</select>
          <select value={sourceId} onChange={(e) => setSourceId(Number(e.target.value))}>{sources.map((s) => <option key={s.id} value={s.id}>{s.name}{s.reachable ? "" : "（不可达）"}</option>)}</select>
          <select value={mode} onChange={(e) => setMode(e.target.value)}><option>缓变</option><option>步进</option></select>
          <button className="primary" onClick={() => api("/校时单", { method: "POST", body: JSON.stringify({ device_id: deviceId, source_id: sourceId, mode }) }).then(load).catch((e) => setErr(String(e.message || e)))}>开校时单</button>
        </div>
      </div>
      <table style={{ marginTop: "1rem" }}>
        <thead><tr><th>ID</th><th>设备</th><th>模式</th><th>状态/冻结</th><th>source 属源</th><th>原始属源/版本</th><th>目标ms</th><th>动作</th></tr></thead>
        <tbody>
          {rows.map((t) => (
            <tr key={t.id}>
              <td>{t.id}</td>
              <td>{t.device_id}</td>
              <td>{t.mode}</td>
              <td>
                <span className={t.status === "在途" ? "badge busy" : "badge ok"}>{t.status}</span>
                {t.frozen ? <div className="badge warn" style={{ marginTop: "0.25rem" }}>冻结·{t.frozen_reason || "源不可达"}</div> : null}
              </td>
              <td className="mono">{sourceName(sources, t.source_id)}</td>
              <td className="mono">{sourceName(sources, t.origin_source_id)} / v{t.source_version}</td>
              <td className="mono">{t.target_ms}</td>
              <td className="row">
                <button disabled={t.status !== "在途"} onClick={() => api(`/校时单/${t.id}/收口`, { method: "POST" }).then(load).catch((e) => setErr(String(e.message || e)))}>收口</button>
                <button className="warn" disabled={t.status !== "在途"} onClick={() => api(`/校时单/${t.id}/失败回滚`, { method: "POST" }).then(load).catch((e) => setErr(String(e.message || e)))}>回滚</button>
                <button disabled={!(t.status === "在途" && t.frozen)} onClick={() => api(`/校时单/${t.id}/解冻`, { method: "POST" }).then(load).catch((e) => setErr(String(e.message || e)))}>解冻</button>
                <select
                  value=""
                  disabled={t.status !== "在途"}
                  onChange={(e) => { const sid = Number(e.target.value); if (sid) api(`/校时单/${t.id}/切源`, { method: "POST", body: JSON.stringify({ source_id: sid }) }).then(load).catch((x) => setErr(String(x.message || x))); }}
                >
                  <option value="">手动切源…</option>
                  {reachableBackups.filter((s) => s.id !== t.source_id).map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
                </select>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      {err && <div className="err">{err}</div>}
    </div>
  );
}
