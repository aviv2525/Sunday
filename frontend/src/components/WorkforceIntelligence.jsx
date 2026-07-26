function StatTile({ label, value, accent }) {
  return (
    <div className="wf-stat-tile" style={{ "--accent-color": accent }}>
      <span className="wf-stat-value">{value}</span>
      <span className="wf-stat-label">{label}</span>
    </div>
  );
}

function EmployeeRow({ employee, metric }) {
  return (
    <div className="wf-employee-row">
      <span className="wf-employee-name">{employee.full_name}</span>
      <span className="wf-employee-metric">{metric}</span>
    </div>
  );
}

export default function WorkforceIntelligence({ data, loading, error }) {
  if (loading) {
    return (
      <div className="card dashboard-card">
        <div className="dash-empty">Loading workforce intelligence…</div>
      </div>
    );
  }

  if (error || !data) {
    return (
      <div className="card dashboard-card">
        <div className="dash-empty">Could not load workforce intelligence data.</div>
      </div>
    );
  }

  const s = data.summary;
  const confidencePct = s.average_twin_confidence != null
    ? `${Math.round(s.average_twin_confidence * 100)}%`
    : "—";
  const trendAvailable = data.trend_data_available;

  return (
    <div className="card dashboard-card" id="workforce-intelligence">
      <div className="dash-header">
        <div>
          <span className="ask-eyebrow">Digital Employees</span>
          <h2>Workforce Intelligence</h2>
          <p className="chart-subtitle">Live Digital Twin data from DynamoDB</p>
        </div>
      </div>

      <div className="wf-stat-grid">
        <StatTile label="Total Employees" value={s.total_employees} accent="#2563eb" />
        <StatTile label="Active Digital Twins" value={s.active_digital_twins} accent="#7c3aed" />
        <StatTile label="Avg Twin Confidence" value={confidencePct} accent="#0891b2" />
        <StatTile label="Updated This Week" value={s.employees_updated_this_week} accent="#059669" />
        <StatTile label="Requiring Attention" value={s.employees_requiring_attention} accent="#dc2626" />
        <StatTile label="Pending Onboarding" value={s.employees_pending_onboarding} accent="#d97706" />
      </div>

      <div className="dash-grid" style={{ marginTop: 20 }}>
        <div className="dash-panel">
          <p className="dash-panel-title">Highest / Lowest Confidence Twin</p>
          {!data.highest_confidence_twin ? (
            <div className="dash-no-data">No Digital Twins yet</div>
          ) : (
            <div className="wf-confidence-pair">
              <div className="wf-confidence-item wf-confidence-high">
                <span>Highest</span>
                <strong>{data.highest_confidence_twin.full_name}</strong>
                <span>{Math.round((data.highest_confidence_twin.profile_confidence ?? 0) * 100)}%</span>
              </div>
              <div className="wf-confidence-item wf-confidence-low">
                <span>Lowest</span>
                <strong>{data.lowest_confidence_twin.full_name}</strong>
                <span>{Math.round((data.lowest_confidence_twin.profile_confidence ?? 0) * 100)}%</span>
              </div>
            </div>
          )}
        </div>

        <div className="dash-panel">
          <p className="dash-panel-title">Employees Requiring Attention</p>
          {data.requiring_attention.length === 0 ? (
            <div className="dash-no-data">No employees currently flagged</div>
          ) : (
            <div className="wf-employee-list">
              {data.requiring_attention.map((e) => (
                <EmployeeRow
                  key={e.employee_id}
                  employee={e}
                  metric={`${Math.round((e.profile_confidence ?? 0) * 100)}% conf · reliability ${e.reliability_score ?? "—"}`}
                />
              ))}
            </div>
          )}
        </div>

        <div className="dash-panel">
          <p className="dash-panel-title">Top Improving Employees</p>
          {!trendAvailable || data.top_improving_employees.length === 0 ? (
            <div className="dash-no-data">
              {trendAvailable
                ? "No employees trending upward yet"
                : "Not enough recalculation history yet — run a weekly performance import to see trends"}
            </div>
          ) : (
            <div className="wf-employee-list">
              {data.top_improving_employees.map((e) => (
                <EmployeeRow key={e.employee_id} employee={e} metric={`+${e.delta}`} />
              ))}
            </div>
          )}
        </div>

        <div className="dash-panel">
          <p className="dash-panel-title">Declining Employees</p>
          {!trendAvailable || data.declining_employees.length === 0 ? (
            <div className="dash-no-data">
              {trendAvailable
                ? "No employees trending downward"
                : "Not enough recalculation history yet — run a weekly performance import to see trends"}
            </div>
          ) : (
            <div className="wf-employee-list">
              {data.declining_employees.map((e) => (
                <EmployeeRow key={e.employee_id} employee={e} metric={e.delta} />
              ))}
            </div>
          )}
        </div>

        <div className="dash-panel dash-panel-full">
          <p className="dash-panel-title">Recent Weekly Imports</p>
          {data.recent_weekly_imports.length === 0 ? (
            <div className="dash-no-data">No weekly performance files imported yet</div>
          ) : (
            <div className="wf-import-list">
              {data.recent_weekly_imports.map((b) => (
                <div key={b.batch_id} className="wf-import-row">
                  <span className="wf-import-date">
                    {b.processed_at ? new Date(b.processed_at).toLocaleString() : "—"}
                  </span>
                  <span>{b.rows_processed ?? 0} rows</span>
                  <span>{b.employees_affected ?? 0} employees</span>
                  <span>{b.twins_updated ?? 0} twins updated</span>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
