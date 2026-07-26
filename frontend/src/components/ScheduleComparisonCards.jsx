const DIMENSION_LABELS = {
  gross_profit: "Gross Profit",
  chemistry: "Chemistry",
  reliability: "Reliability",
  workforce_balance: "Workforce Balance",
  workload_safety: "Workload Safety",
};

function DimensionBar({ label, value }) {
  return (
    <div className="dimension-bar-row">
      <span className="dimension-bar-label">{label}</span>
      <div className="dimension-bar-track">
        <div className="dimension-bar-fill" style={{ width: `${Math.max(0, Math.min(100, value ?? 0))}%` }} />
      </div>
      <span className="dimension-bar-value">{value ?? "—"}</span>
    </div>
  );
}

/**
 * Dedicated side-by-side comparison cards for the Planning Engine's exactly
 * 2 alternatives (Optimal Balanced / Financial Balanced).
 *
 * Simplified workflow (Option A, per explicit UX feedback): each card has
 * exactly ONE primary action -- Select. "View details" is a small
 * secondary link (genuinely different content, the shift-by-shift table,
 * not a duplicate of Select). Once a schedule is selected, ONE single
 * "Run Simulation" call-to-action appears below the grid -- not repeated
 * on every card before a decision has even been made.
 */
export default function ScheduleComparisonCards({ schedules, onSelect, onViewDetails, onRunSimulation, selectingId }) {
  const selectedSchedule = schedules.find((s) => s.status === "selected");

  return (
    <div>
      <div className="schedule-compare-grid">
        {schedules.map((schedule) => {
          const isSelected = schedule.status === "selected";
          const thresholds = schedule.minimum_threshold_check;
          const failsThresholds = thresholds && thresholds.meets_minimum_thresholds === false;

          return (
            <div key={schedule.schedule_id} className={`schedule-compare-card${isSelected ? " schedule-compare-card-selected" : ""}`}>
              <div className="schedule-compare-header">
                <div>
                  <span className="schedule-compare-label">{schedule.label}</span>
                  <span className="schedule-compare-objective">{schedule.objective}</span>
                </div>
                <span className="schedule-compare-score">{schedule.overall_schedule_score}</span>
              </div>

              {isSelected && <div className="result-box success" style={{ margin: "8px 0 0" }}>✓ Selected for this cycle</div>}
              {failsThresholds && (
                <div className="result-box error" style={{ margin: "8px 0 0" }}>
                  ⚠ Below minimum thresholds: {Object.keys(thresholds.violations || {}).join(", ")}
                </div>
              )}

              <div className="schedule-compare-headline-metrics">
                <div>
                  <span>Predicted Weekly Gross Profit</span>
                  <strong>₪{Number(schedule.predicted_weekly_gross_profit_ils ?? 0).toLocaleString()}</strong>
                </div>
                <div>
                  <span>Predicted Weekly Sales</span>
                  <strong>₪{Number(schedule.predicted_weekly_sales_ils ?? 0).toLocaleString()}</strong>
                </div>
                <div>
                  <span>Coverage</span>
                  <strong>{schedule.coverage_percentage}%</strong>
                </div>
              </div>

              <div className="dimension-bar-group">
                {Object.entries(schedule.dimension_scores ?? {}).map(([key, value]) => (
                  <DimensionBar key={key} label={DIMENSION_LABELS[key] ?? key} value={value} />
                ))}
              </div>

              <p className="scenario-explanation">{schedule.explanation}</p>

              <div className="schedule-compare-actions">
                {onViewDetails && (
                  <button type="button" className="schedule-compare-detail-link" onClick={() => onViewDetails(schedule)}>
                    View shift-by-shift details →
                  </button>
                )}
                <button
                  type="button"
                  className="primary-btn"
                  style={{ marginTop: 0 }}
                  disabled={isSelected || selectingId === schedule.schedule_id}
                  onClick={() => onSelect?.(schedule)}
                >
                  {isSelected ? "✓ Selected" : selectingId === schedule.schedule_id ? "Selecting…" : "Select This Schedule"}
                </button>
              </div>
            </div>
          );
        })}
      </div>

      {selectedSchedule && onRunSimulation && (
        <div className="schedule-next-step">
          <div>
            <strong>{selectedSchedule.label}</strong> is selected for this cycle.
            <span> Ready to evaluate it with a Virtual Shift Simulation.</span>
          </div>
          <button type="button" className="primary-btn" style={{ marginTop: 0 }} onClick={() => onRunSimulation(selectedSchedule)}>
            ▶ Run Simulation
          </button>
        </div>
      )}
    </div>
  );
}
