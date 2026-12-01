import React, { useEffect, useState } from "react";
import { api } from "../api";

export default function Slews() {
  const [rows, setRows] = useState([]);
  const [tickets, setTickets] = useState([]);
  const [sources, setSources] = useState([]);
  const [tid, setTid] = useState(0);
  const [err, setErr] = useState("");
  const load = () =>
    Promise.all([api("/拧表"), api("/校时单"), api("/源钟")])
      .then(([a, b, c]) => {
        setRows(a);
        setSources(c);
        const open = b.filter((x) => x.status === "在途" && x.mode === "缓变");
        setTickets(open);
        if (open[0]) setTid(open[0].id);
      })
      .catch((e) => setErr(String(e.message || e)));
  useEffect(() => { load(); }, []);
  const srcName = (id) => { const s = sources.find((x) => x.id === id); return s ? s.name : `源#${id}`; };
  const selected = tickets.find((t) => t.id === tid);
  return (
    <div>
      <h1>拧表轨</h1>
      <p className="muted">缓变模式：按剩余差值一点点拧。冻结单或所属源不可达时，统一闸门拒绝（或按切源口径补切源后续拧）。</p>
      <div className="row" style={{ marginTop: "0.8rem" }}>
        <select value={tid} onChange={(e) => setTid(Number(e.target.value))}>
          {tickets.map((t) => <option key={t.id} value={t.id}>单#{t.id} · {srcName(t.source_id)}{t.frozen ? " · 冻结" : ""}</option>)}
        </select>
        <button
          className="primary"
          disabled={!tid || (selected && selected.frozen)}
          onClick={() => api(`/拧表/${tid}`, { method: "POST", body: JSON.stringify({ apply_ms: 500 }) }).then(load).catch((e) => { setErr(String(e.message || e)); load(); })}
        >
          拧 500ms
        </button>
        {selected && selected.frozen && <span className="badge warn">已冻结：{selected.frozen_reason || "源不可达"}，拧表禁放行</span>}
        {selected && !selected.frozen && <span className="badge ok">属源 {srcName(selected.source_id)} 可达，可拧</span>}
      </div>
      <table style={{ marginTop: "1rem" }}>
        <thead><tr><th>ID</th><th>单</th><th>速率ppm</th><th>剩余ms</th><th>结果</th></tr></thead>
        <tbody>{rows.map((r) => <tr key={r.id}><td>{r.id}</td><td>{r.ticket_id}</td><td>{r.rate_ppm}</td><td>{r.remain_ms}</td><td>{r.result}</td></tr>)}</tbody>
      </table>
      {err && <div className="err">{err}</div>}
    </div>
  );
}
