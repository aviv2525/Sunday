import { useEffect, useState } from "react";

function getBranchCity(b) {
  return b.branch_city ?? b.city ?? "";
}

function startOfWeek(date) {
  const d = new Date(date);
  const day = d.getDay(); // 0=Sun
  const diff = day === 0 ? -6 : 1 - day; // Monday start
  d.setDate(d.getDate() + diff);
  d.setHours(0, 0, 0, 0);
  return d;
}

function formatRange(start) {
  const end = new Date(start);
  end.setDate(end.getDate() + 6);
  const fmt = (d) => d.toLocaleDateString(undefined, { month: "short", day: "numeric" });
  return `${fmt(start)} – ${fmt(end)}`;
}

/**
 * Persistent context bar: branch/week context the AI Agent and Planning
 * Engine pages share, plus a live model/connectivity indicator. Branch and
 * week selections are lifted to App.jsx so AgentChat, Weekly Planning, and
 * the AI Agent's own session carry the same context.
 */
export default function TopBar({ branchId, onBranchChange, weekStart, onWeekChange, agentStatus }) {
  const [branches, setBranches] = useState([]);

  useEffect(() => {
    fetch("/branches").then((r) => r.json()).then((d) => setBranches(d.branches ?? [])).catch(() => {});
  }, []);

  const shiftWeek = (deltaDays) => {
    const next = new Date(weekStart);
    next.setDate(next.getDate() + deltaDays);
    onWeekChange(startOfWeek(next));
  };

  return (
    <div className="topbar">
      <div className="topbar-field">
        <label>Branch</label>
        <select value={branchId ?? ""} onChange={(e) => onBranchChange(e.target.value ? Number(e.target.value) : null)}>
          <option value="">All branches</option>
          {branches.map((b) => <option key={b.branch_id} value={b.branch_id}>{getBranchCity(b)} Branch</option>)}
        </select>
      </div>

      <div className="topbar-field">
        <label>Week</label>
        <div className="topbar-week">
          <span className="topbar-control">{formatRange(weekStart)}</span>
          <button type="button" className="topbar-week-btn" onClick={() => shiftWeek(-7)} title="Previous week">‹</button>
          <button type="button" className="topbar-week-btn" onClick={() => shiftWeek(7)} title="Next week">›</button>
          <button type="button" className="topbar-today-btn" onClick={() => onWeekChange(startOfWeek(new Date()))}>Today</button>
        </div>
      </div>

      <div className="topbar-spacer" />

      <div className="topbar-status-pill">
        <span className="topbar-status-pill-top">
          <span className="status-dot" style={{ margin: 0 }} />
          {agentStatus?.ok ? "Data Synced" : "Checking…"}
        </span>
        <span className="topbar-status-pill-sub">Live from DynamoDB</span>
      </div>

      <div className="topbar-field">
        <label>Model</label>
        <span className="topbar-control">
          {agentStatus?.ok ? `☁ ${agentStatus.model}` : "—"}
        </span>
      </div>
    </div>
  );
}

export { startOfWeek };
