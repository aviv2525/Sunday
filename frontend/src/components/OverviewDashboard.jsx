import { useState, useEffect } from "react";

function KpiCard({ label, value, accent, sub }) {
  return (
    <div className="stat-card" style={{ "--accent-color": accent }}>
      <p>{label}</p>
      <h3>{value}</h3>
      {sub && <span>{sub}</span>}
    </div>
  );
}

function timeAgo(isoString) {
  if (!isoString) return "—";
  const then = new Date(isoString).getTime();
  const diffMinutes = Math.round((Date.now() - then) / 60000);
  if (diffMinutes < 1) return "just now";
  if (diffMinutes < 60) return `${diffMinutes}m ago`;
  const diffHours = Math.round(diffMinutes / 60);
  if (diffHours < 24) return `${diffHours}h ago`;
  return `${Math.round(diffHours / 24)}d ago`;
}

export default function OverviewDashboard({ onOpenShiftSubmissions, onOpenWeeklySchedules, onOpenSimulation, onOpenDigitalTwinCenter, onOpenEmployees }) {
  const [overview, setOverview] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);

  useEffect(() => {
    fetch("/platform/overview")
      .then((r) => r.json())
      .then((data) => { setOverview(data); setLoading(false); })
      .catch((err) => { setError(err.message); setLoading(false); });
  }, []);

  if (loading) return <div className="card dashboard-card"><div className="emp-empty">Loading platform overview…</div></div>;
  if (error || !overview) return <div className="card dashboard-card"><div className="result-box error">Could not load platform overview{error ? `: ${error}` : "."}</div></div>;

  const kpis = overview.kpis;

  return (
    <div className="card dashboard-card" id="overview-dashboard">
      <div className="dash-header">
        <div>
          <span className="ask-eyebrow">Sunday</span>
          <h2>Platform Overview</h2>
          <p className="chart-subtitle">Real-time operational status across your workforce</p>
        </div>
      </div>

      <div className="stats-grid" style={{ marginBottom: 24 }}>
        <KpiCard label="Active Employees" value={kpis.active_employees} accent="#2563eb" />
        <KpiCard label="Active Digital Twins" value={kpis.active_digital_twins} accent="#7c3aed" />
        <KpiCard label="Weekly Schedules Generated" value={kpis.weekly_schedules_generated} accent="#0891b2" />
        <KpiCard label="Simulations Run" value={kpis.simulations_run} accent="#059669" />
        <KpiCard
          label="Predicted Weekly Sales"
          value={kpis.predicted_weekly_sales_ils != null ? `₪${Number(kpis.predicted_weekly_sales_ils).toLocaleString()}` : "—"}
          accent="#d97706"
          sub={kpis.predicted_weekly_sales_source ? `from ${kpis.predicted_weekly_sales_source}` : "No prediction yet"}
        />
        <KpiCard
          label="Workforce Coverage"
          value={kpis.workforce_coverage_percentage != null ? `${kpis.workforce_coverage_percentage}%` : "—"}
          accent="#16a34a"
          sub={kpis.workforce_coverage_source ? `from ${kpis.workforce_coverage_source}` : "No schedule yet"}
        />
        <KpiCard
          label="Workforce Risk"
          value={kpis.workforce_risk_burnout_score != null ? kpis.workforce_risk_burnout_score : "—"}
          accent="#dc2626"
          sub="Burnout risk score (latest simulation)"
        />
        <KpiCard
          label="Cloud Sync Status"
          value={kpis.cloud_sync_status === "connected" ? "Connected" : "Disconnected"}
          accent={kpis.cloud_sync_status === "connected" ? "#16a34a" : "#dc2626"}
        />
      </div>

      <div className="dash-grid">
        <div className="dash-panel dash-panel-full">
          <p className="dash-panel-title">Recent Activity</p>
          {overview.recent_activity.length === 0 ? (
            <div className="dash-no-data">No activity recorded yet. Upload shift submissions to get started.</div>
          ) : (
            <div className="wf-import-list">
              {overview.recent_activity.map((event, i) => (
                <div key={i} className="wf-import-row" style={{ gridTemplateColumns: "1fr auto" }}>
                  <span>{event.message}</span>
                  <span className="wf-import-date">{timeAgo(event.timestamp)}</span>
                </div>
              ))}
            </div>
          )}
        </div>

        <div className="dash-panel">
          <p className="dash-panel-title">System Status</p>
          <div className="wf-import-row" style={{ gridTemplateColumns: "1fr auto" }}>
            <span>Cloud</span>
            <span className={`status-badge ${overview.system_status.cloud.connected ? "status-active" : "status-inactive"}`}>
              {overview.system_status.cloud.connected ? "Connected" : "Disconnected"}
            </span>
          </div>
          <div className="wf-import-row" style={{ gridTemplateColumns: "1fr auto" }}>
            <span>Planning Engine</span>
            <span className={`status-badge ${overview.system_status.planning_engine.active ? "status-active" : ""}`}>
              {overview.system_status.planning_engine.active ? "Operational" : "No Activity Yet"}
            </span>
          </div>
          <div className="wf-import-row" style={{ gridTemplateColumns: "1fr auto" }}>
            <span>Simulation Engine</span>
            <span className={`status-badge ${overview.system_status.simulation_engine.active ? "status-active" : ""}`}>
              {overview.system_status.simulation_engine.active ? "Operational" : "No Activity Yet"}
            </span>
          </div>
        </div>

        <div className="dash-panel">
          <p className="dash-panel-title">Quick Actions</p>
          <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
            <button className="secondary-btn" onClick={onOpenShiftSubmissions}>▤ Upload Shift Submissions</button>
            <button className="secondary-btn" onClick={onOpenWeeklySchedules}>▶ Generate Weekly Schedules</button>
            <button className="secondary-btn" onClick={onOpenSimulation}>▶ Run Simulation</button>
            <button className="secondary-btn" onClick={onOpenDigitalTwinCenter}>◈ Digital Twin Center</button>
            <button className="secondary-btn" onClick={onOpenEmployees}>◉ Employee Management</button>
          </div>
        </div>
      </div>
    </div>
  );
}
