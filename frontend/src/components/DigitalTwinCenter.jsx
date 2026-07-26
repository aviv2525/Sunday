import { useState, useEffect } from "react";

const CATEGORY_LABELS = {
  sales_readiness: "Sales Readiness",
  customer_service: "Customer Service",
  reliability: "Reliability",
  teamwork: "Teamwork",
  initiative: "Initiative",
  availability: "Availability",
  retention_intent: "Retention Intent",
  physical_readiness: "Physical Readiness",
};
const CATEGORIES = Object.keys(CATEGORY_LABELS);

function CategoryBar({ label, value }) {
  const pct = Math.max(0, Math.min(100, Number(value) || 0));
  return (
    <div className="twin-bar-row">
      <span className="twin-bar-label">{label}</span>
      <div className="twin-bar-track">
        <div className="twin-bar-fill" style={{ width: `${pct}%` }} />
      </div>
      <span className="twin-bar-value">{pct.toFixed(0)}</span>
    </div>
  );
}

function EmployeeCard({ employee, onOpen }) {
  const score = employee.overall_twin_score;
  const confidence = employee.profile_confidence;
  return (
    <button className="twin-card" onClick={() => onOpen(employee)}>
      <div className="twin-card-header">
        <div className="twin-card-avatar">{employee.full_name?.charAt(0) ?? "?"}</div>
        <div style={{ flex: 1, minWidth: 0 }}>
          <p className="twin-card-name">{employee.full_name}</p>
          <p className="twin-card-role">{employee.role} · {employee.branch_city}</p>
        </div>
        <span className={`status-badge status-${(employee.status ?? "").toLowerCase().replace(/\s+/g, "-")}`}>
          {employee.status}
        </span>
      </div>
      <div className="twin-card-metrics">
        <div>
          <span className="twin-card-metric-value">{score != null ? Number(score).toFixed(1) : "—"}</span>
          <span className="twin-card-metric-label">Twin Score</span>
        </div>
        <div>
          <span className="twin-card-metric-value">{confidence != null ? `${Math.round(confidence * 100)}%` : "—"}</span>
          <span className="twin-card-metric-label">Confidence</span>
        </div>
      </div>
    </button>
  );
}

function TwinDetail({ employee, twin, loading, onClose }) {
  const categoryEntries = CATEGORIES.map((c) => ({
    key: c, label: CATEGORY_LABELS[c], value: twin?.[`${c}_score`],
    baseline: twin?.[`baseline_${c}_score`],
  }));

  const sorted = [...categoryEntries].filter((e) => e.value != null).sort((a, b) => b.value - a.value);
  const strengths = sorted.slice(0, 2);
  const attentionAreas = sorted.slice(-2).reverse();

  return (
    <div className="modal-overlay" onClick={onClose}>
      <div className="modal-panel modal-panel-wide" onClick={(e) => e.stopPropagation()}>
        <div className="section-heading">
          <div>
            <span className="ask-eyebrow">Digital Twin</span>
            <h2>{employee.full_name}</h2>
            <p>{employee.role} · {employee.branch_city} · {employee.tenure_months} months tenure</p>
          </div>
          <button className="modal-close" onClick={onClose} title="Close" style={{ position: "static", flexShrink: 0 }}>✕</button>
        </div>

        {loading ? (
          <div className="emp-empty">Loading Digital Twin…</div>
        ) : !twin ? (
          <div className="dash-no-data">No Digital Twin found for this employee yet.</div>
        ) : (
          <div>
            <div className="wf-stat-grid" style={{ marginBottom: 20 }}>
              <div className="wf-stat-tile" style={{ "--accent-color": "#2563eb" }}>
                <span className="wf-stat-value">{Number(twin.overall_twin_score ?? 0).toFixed(1)}</span>
                <span className="wf-stat-label">Overall Twin Score</span>
              </div>
              <div className="wf-stat-tile" style={{ "--accent-color": "#059669" }}>
                <span className="wf-stat-value">{Math.round((twin.profile_confidence ?? 0) * 100)}%</span>
                <span className="wf-stat-label">Confidence</span>
              </div>
              <div className="wf-stat-tile" style={{ "--accent-color": "#7c3aed" }}>
                <span className="wf-stat-value">{twin.completed_shifts_total ?? 0}</span>
                <span className="wf-stat-label">Completed Shifts</span>
              </div>
              <div className="wf-stat-tile" style={{ "--accent-color": "#d97706" }}>
                <span className="wf-stat-value">v{twin.twin_version ?? 1}</span>
                <span className="wf-stat-label">Twin Version</span>
              </div>
            </div>

            <div className="dash-grid">
              <div className="dash-panel dash-panel-full">
                <p className="dash-panel-title">Category Scores</p>
                <div className="twin-bar-list">
                  {categoryEntries.map((c) => <CategoryBar key={c.key} label={c.label} value={c.value} />)}
                </div>
              </div>

              <div className="dash-panel">
                <p className="dash-panel-title">Strengths</p>
                {strengths.map((s) => (
                  <div key={s.key} className="wf-import-row" style={{ gridTemplateColumns: "1fr auto" }}>
                    <span>{s.label}</span>
                    <span className="score-badge">{Number(s.value).toFixed(0)}</span>
                  </div>
                ))}
              </div>

              <div className="dash-panel">
                <p className="dash-panel-title">Attention Areas</p>
                {attentionAreas.map((s) => (
                  <div key={s.key} className="wf-import-row" style={{ gridTemplateColumns: "1fr auto" }}>
                    <span>{s.label}</span>
                    <span className="risk-flag">{Number(s.value).toFixed(0)}</span>
                  </div>
                ))}
              </div>

              <div className="dash-panel">
                <p className="dash-panel-title">Performance Trend</p>
                {categoryEntries.some((c) => c.baseline != null) ? (
                  categoryEntries.filter((c) => c.baseline != null).map((c) => {
                    const delta = Math.round((c.value - c.baseline) * 10) / 10;
                    return (
                      <div key={c.key} className="wf-import-row" style={{ gridTemplateColumns: "1.2fr auto" }}>
                        <span>{c.label}</span>
                        <span style={{ color: delta > 0 ? "#16a34a" : delta < 0 ? "#dc2626" : "var(--muted)" }}>
                          {delta > 0 ? "▲" : delta < 0 ? "▼" : "—"} {Math.abs(delta).toFixed(1)}
                        </span>
                      </div>
                    );
                  })
                ) : (
                  <div className="dash-no-data">No recalculation history yet — this Twin still reflects its initial questionnaire baseline.</div>
                )}
              </div>

              <div className="dash-panel dash-panel-full">
                <p className="dash-panel-title">Historical Performance Summary</p>
                <div className="wf-stat-grid">
                  <div className="wf-stat-tile" style={{ "--accent-color": "#0891b2" }}>
                    <span className="wf-stat-value">{Number(twin.hours_worked_total ?? 0).toFixed(0)}h</span>
                    <span className="wf-stat-label">Hours Worked</span>
                  </div>
                  <div className="wf-stat-tile" style={{ "--accent-color": "#2563eb" }}>
                    <span className="wf-stat-value">₪{Number(twin.sales_total_ils ?? 0).toLocaleString()}</span>
                    <span className="wf-stat-label">Total Sales</span>
                  </div>
                  <div className="wf-stat-tile" style={{ "--accent-color": "#059669" }}>
                    <span className="wf-stat-value">₪{Number(twin.gross_profit_total_ils ?? 0).toLocaleString()}</span>
                    <span className="wf-stat-label">Total Profit</span>
                  </div>
                  <div className="wf-stat-tile" style={{ "--accent-color": "#7c3aed" }}>
                    <span className="wf-stat-value">₪{Number(twin.sales_per_hour_ils ?? 0).toFixed(0)}/h</span>
                    <span className="wf-stat-label">Sales per Hour</span>
                  </div>
                </div>
              </div>

              <div className="dash-panel dash-panel-full">
                <p className="dash-panel-title">AI Insights</p>
                <div className="dash-no-data">
                  AI-generated insights for this employee will appear here once the AI Assistant is connected.
                </div>
              </div>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}

export default function DigitalTwinCenter({ onClose }) {
  const [employees, setEmployees] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [search, setSearch] = useState("");
  const [selected, setSelected] = useState(null);
  const [twin, setTwin] = useState(null);
  const [twinLoading, setTwinLoading] = useState(false);

  useEffect(() => {
    fetch("/employees")
      .then((r) => r.json())
      .then((data) => { setEmployees(data.employees ?? []); setLoading(false); })
      .catch((err) => { setError(err.message); setLoading(false); });
  }, []);

  const openEmployee = (employee) => {
    setSelected(employee);
    setTwin(null);
    setTwinLoading(true);
    fetch(`/employees/${employee.employee_id}/twin`)
      .then((r) => r.json())
      .then((data) => { setTwin(data.digital_twin ?? null); setTwinLoading(false); })
      .catch(() => setTwinLoading(false));
  };

  const filtered = employees.filter((e) =>
    !search.trim() || e.full_name?.toLowerCase().includes(search.trim().toLowerCase()) || e.branch_city?.toLowerCase().includes(search.trim().toLowerCase())
  );

  return (
    <div className="modal-overlay" onClick={onClose}>
      <div className="modal-panel modal-panel-wide" onClick={(e) => e.stopPropagation()}>
        <div className="section-heading">
          <div>
            <span className="ask-eyebrow">Digital Twin Center</span>
            <h2>Employee Digital Twins</h2>
            <p>Browse every employee's Digital Twin — scores, trends, strengths, and attention areas.</p>
          </div>
          <button className="modal-close" onClick={onClose} title="Close" style={{ position: "static", flexShrink: 0 }}>✕</button>
        </div>

        <input
          type="text"
          placeholder="Search by name or branch…"
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          style={{ marginBottom: 16, width: "100%", padding: "10px 14px", borderRadius: 10, border: "1px solid var(--border)" }}
        />

        {loading ? (
          <div className="emp-empty">Loading employees…</div>
        ) : error ? (
          <div className="result-box error">{error}</div>
        ) : filtered.length === 0 ? (
          <div className="dash-no-data">No employees match this search.</div>
        ) : (
          <div className="twin-card-grid">
            {filtered.map((e) => <EmployeeCard key={e.employee_id} employee={e} onOpen={openEmployee} />)}
          </div>
        )}

        {selected && (
          <TwinDetail employee={selected} twin={twin} loading={twinLoading} onClose={() => setSelected(null)} />
        )}
      </div>
    </div>
  );
}
