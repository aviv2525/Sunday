const CATEGORY_LABELS = {
  sales_readiness: "Sales Readiness",
  customer_service: "Customer Service",
  reliability: "Reliability",
  physical_readiness: "Physical Readiness",
};

export default function DigitalWorkforceHealth({ changes, trendDataAvailable, loading }) {
  if (loading) return null;

  return (
    <div className="card dashboard-card" id="digital-workforce-health">
      <div className="dash-header">
        <div>
          <span className="ask-eyebrow">Digital Twin Changes</span>
          <h2>Digital Workforce Health</h2>
          <p className="chart-subtitle">Category-level changes since each employee's questionnaire baseline</p>
        </div>
      </div>

      {!trendDataAvailable ? (
        <div className="dash-no-data">
          No Digital Twins have been recalculated yet. Health changes appear here once a weekly performance
          import updates at least one employee.
        </div>
      ) : changes.length === 0 ? (
        <div className="dash-no-data">No significant category changes detected yet.</div>
      ) : (
        <div className="wf-health-feed">
          {changes.map((c) => (
            <div key={`${c.employee_id}-${c.category}`} className={`wf-health-row wf-health-${c.direction}`}>
              <span className="wf-health-icon">{c.direction === "improved" ? "▲" : "▼"}</span>
              <span className="wf-health-text">
                <strong>{c.full_name}</strong>: {CATEGORY_LABELS[c.category] ?? c.category} {c.direction}{" "}
                ({Number(c.baseline_value).toFixed(1)} → {Number(c.current_value).toFixed(1)})
              </span>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
