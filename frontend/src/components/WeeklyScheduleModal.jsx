import { useState, useEffect } from "react";

const FALLBACK_CITIES = ["Tel Aviv", "Ramat Gan", "Rishon LeZion", "Jerusalem", "Haifa", "Beer Sheva", "Netanya", "Eilat"];
const DAY_ORDER = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];

function getBranchCity(b) {
  return b.branch_city ?? b.city ?? "";
}

function RiskFlagPills({ flags }) {
  if (!flags || flags.length === 0) return null;
  return (
    <div className="risk-flag-row">
      {flags.map((f) => (
        <span key={f} className={`risk-flag risk-flag-${f}`}>{f.replace(/_/g, " ")}</span>
      ))}
    </div>
  );
}

function ScheduleCard({ schedule, isSelected, onViewDetails, onSelect, selecting }) {
  return (
    <div className={`scenario-card${isSelected ? " scenario-card-selected" : ""}`}>
      <div className="scenario-card-header">
        <span className="scenario-label">{schedule.label}</span>
        <span className="scenario-score">{schedule.overall_schedule_score}</span>
      </div>
      {isSelected && <div className="result-box success" style={{ margin: 0 }}>✓ Ready for Virtual Shift Simulation</div>}
      <div className="scenario-metrics">
        <div><span>Coverage</span><strong>{schedule.coverage_percentage}%</strong></div>
        <div><span>Unfilled Shifts</span><strong>{schedule.unfilled_shifts.length} / 14</strong></div>
        <div><span>Predicted Weekly Sales</span><strong>₪{Number(schedule.predicted_weekly_sales_ils).toLocaleString()}</strong></div>
        <div><span>Avg Operational Risk</span><strong>{schedule.risk_summary.average_operational_risk}</strong></div>
        <div><span>Overloaded Employees</span><strong>{schedule.risk_summary.overloaded_employee_count}</strong></div>
        <div><span>Zero-Assigned Employees</span><strong>{schedule.risk_summary.zero_assigned_employee_count}</strong></div>
      </div>
      <p className="scenario-explanation">{schedule.explanation}</p>
      <div className="wizard-actions" style={{ marginTop: 0, paddingTop: 12 }}>
        <button type="button" className="secondary-btn" onClick={() => onViewDetails(schedule)}>
          Open Full Schedule
        </button>
        <button
          type="button"
          className="primary-btn"
          style={{ marginTop: 0 }}
          disabled={isSelected || selecting}
          onClick={() => onSelect(schedule)}
        >
          {isSelected ? "✓ Selected" : selecting ? "Selecting…" : "Select This Schedule"}
        </button>
      </div>
    </div>
  );
}

function ScheduleDetail({ schedule, onBack }) {
  const byDay = DAY_ORDER
    .map((day) => ({ day, shifts: schedule.shifts.filter((s) => s.day_of_week === day) }))
    .filter((d) => d.shifts.length > 0);

  return (
    <div>
      <div className="wizard-actions" style={{ marginTop: 0, borderTop: "none", paddingTop: 0, justifyContent: "flex-start" }}>
        <button type="button" className="secondary-btn" onClick={onBack}>← Back to Comparison</button>
      </div>
      <p className="dash-panel-title" style={{ marginTop: 12 }}>
        {schedule.label} — {schedule.branch_city}, {schedule.week_start} to {schedule.week_end}
      </p>

      <div className="emp-table-wrap" style={{ marginBottom: 20 }}>
        <table className="emp-table">
          <thead>
            <tr>
              <th>Day</th><th>Date</th><th>Shift</th><th>Required</th><th>Assigned</th>
              <th>Team Score</th><th>Status</th><th>Risk Flags</th>
            </tr>
          </thead>
          <tbody>
            {byDay.map(({ day, shifts }) =>
              shifts.map((s) => (
                <tr key={`${s.date}-${s.shift_type}`}>
                  <td>{day}</td>
                  <td>{s.date}</td>
                  <td>{s.shift_type}</td>
                  <td>{s.required_employee_count}</td>
                  <td>
                    {s.assigned_employees.length === 0
                      ? <span style={{ color: "var(--muted)" }}>None</span>
                      : s.assigned_employees.map((e) => <span key={e.employee_id} className="pill" style={{ marginRight: 4 }}>{e.full_name}</span>)}
                  </td>
                  <td>{s.team_score}</td>
                  <td>
                    <span className={`staffing-status staffing-status-${s.staffing_status}`}>{s.staffing_status}</span>
                  </td>
                  <td><RiskFlagPills flags={s.risk_flags} /></td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>

      <p className="dash-panel-title">Employee Workload Summary</p>
      <div className="emp-table-wrap">
        <table className="emp-table">
          <thead>
            <tr>
              <th>Employee</th><th>Assigned Shifts</th><th>Hours</th><th>Morning</th><th>Evening</th>
              <th>Weekend</th><th>Requested</th><th>% of Availability Used</th>
            </tr>
          </thead>
          <tbody>
            {schedule.employee_workload_summary.map((w) => {
              const flagged =
                schedule.risk_summary.overloaded_employee_ids.includes(w.employee_id) ? "overloaded"
                : schedule.risk_summary.zero_assigned_employee_ids.includes(w.employee_id) ? "zero-assigned"
                : schedule.risk_summary.under_assigned_employee_ids.includes(w.employee_id) ? "under-assigned"
                : null;
              return (
                <tr key={w.employee_id}>
                  <td>{w.full_name}{flagged && <span className={`fairness-flag fairness-flag-${flagged}`}>{flagged.replace("-", " ")}</span>}</td>
                  <td>{w.assigned_shifts}</td>
                  <td>{w.estimated_hours}h</td>
                  <td>{w.morning_shifts}</td>
                  <td>{w.evening_shifts}</td>
                  <td>{w.weekend_shifts}</td>
                  <td>{w.requested_available_shifts}</td>
                  <td>{w.assigned_pct_of_availability}%</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      <p className="wizard-step-intro" style={{ marginTop: 10 }}>{schedule.risk_summary.compliance_note}</p>
    </div>
  );
}

/**
 * Weekly Schedule comparison "page" (Step 12): generates complete weekly
 * schedule alternatives from a confirmed shift-submission batch, lets the
 * manager compare/inspect/select one, and export it. This is the sole
 * scheduling entry point -- the earlier single-shift Virtual Shift tool
 * was retired once this superseded it.
 */
export default function WeeklyScheduleModal({ latestBatch, onClose, onScheduleSelected }) {
  const [phase, setPhase] = useState("form"); // form | generating | compare | detail | error
  const [branches, setBranches] = useState([]);
  const [branchId, setBranchId] = useState("");
  const [error, setError] = useState(null);

  const [cycle, setCycle] = useState(null);
  const [schedules, setSchedules] = useState([]);
  const [detailSchedule, setDetailSchedule] = useState(null);
  const [selectingId, setSelectingId] = useState(null);

  useEffect(() => {
    fetch("/branches")
      .then((r) => r.json())
      .then((data) => setBranches(data.branches ?? []))
      .catch(() => { /* form still works with the fallback city list */ });
  }, []);

  const cityOptions = branches.length > 0
    ? branches.map((b) => ({ id: b.branch_id, city: getBranchCity(b) }))
    : FALLBACK_CITIES.map((city, i) => ({ id: i + 1, city }));

  const batchConfirmed = latestBatch?.status === "confirmed";

  const handleGenerate = async (e) => {
    e.preventDefault();
    if (!batchConfirmed || !branchId) return;
    setPhase("generating");
    setError(null);
    try {
      const res = await fetch("/weekly-schedules/generate", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          submission_batch_id: latestBatch.batch_id,
          branch_id: Number(branchId),
        }),
      });
      const data = await res.json();
      if (res.ok) {
        setCycle(data.scheduling_cycle);
        setSchedules(data.schedules);
        setPhase("compare");
      } else {
        setError(data.errors ? data.errors.join(" · ") : (data.error || `Server error ${res.status}`));
        setPhase("error");
      }
    } catch (err) {
      setError(`Could not reach server: ${err.message}`);
      setPhase("error");
    }
  };

  const handleSelect = async (schedule) => {
    setSelectingId(schedule.schedule_id);
    try {
      const res = await fetch(`/weekly-schedules/${schedule.schedule_id}/select`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ selected_by: "Manager" }),
      });
      const data = await res.json();
      if (res.ok) {
        setSchedules((prev) => prev.map((s) => ({
          ...s,
          status: s.schedule_id === schedule.schedule_id ? "selected" : "candidate",
        })));
        onScheduleSelected?.(data);
      } else {
        setError(data.error || `Server error ${res.status}`);
      }
    } catch (err) {
      setError(`Could not reach server: ${err.message}`);
    } finally {
      setSelectingId(null);
    }
  };

  const handleReset = () => {
    setPhase("form");
    setError(null);
    setCycle(null);
    setSchedules([]);
    setDetailSchedule(null);
  };

  return (
    <div className="modal-overlay" onClick={onClose}>
      <div className="modal-panel modal-panel-wide" onClick={(e) => e.stopPropagation()}>
        <div className="section-heading">
          <div>
            <h2>Weekly Schedule Generation</h2>
            <p>Generate, compare, and select a complete weekly work schedule.</p>
          </div>
          <button className="modal-close" onClick={onClose} title="Close" style={{ position: "static", flexShrink: 0 }}>✕</button>
        </div>

        {!batchConfirmed && phase === "form" && (
          <div className="result-box info">
            No confirmed shift-submission batch is available yet. Upload and confirm this week's submissions
            (Shift Submissions) before generating weekly schedules.
          </div>
        )}

        {phase === "form" && (
          <form className="emp-form" onSubmit={handleGenerate}>
            <div className="emp-form-grid">
              <label>
                Branch
                <select required value={branchId} onChange={(e) => setBranchId(e.target.value)}>
                  <option value="">Select branch…</option>
                  {cityOptions.map((c) => <option key={c.id} value={c.id}>{c.city}</option>)}
                </select>
              </label>
            </div>
            <p className="wizard-step-intro" style={{ marginTop: 12 }}>
              Uses confirmed batch <code>{latestBatch?.batch_id?.slice(0, 12) ?? "—"}…</code> (week of{" "}
              {latestBatch?.week ?? "—"}). Staffing requirements default to each branch's historical average
              headcount; overrides aren't exposed in this UI yet.
            </p>
            <button className="primary-btn" type="submit" disabled={!batchConfirmed || !branchId} style={{ marginTop: 8 }}>
              ▶ Generate Weekly Schedules
            </button>
          </form>
        )}

        {phase === "generating" && (
          <div className="sim-progress">
            <div className="sim-progress-row sim-progress-active">
              <span className="sim-progress-icon"><span className="sim-spinner" /></span>
              <span className="sim-progress-label">Generating complete weekly schedule alternatives…</span>
            </div>
          </div>
        )}

        {phase === "error" && (
          <div>
            <div className="result-box error">{error}</div>
            <div className="wizard-actions" style={{ justifyContent: "flex-end", borderTop: "none", paddingTop: 0 }}>
              <button type="button" className="secondary-btn" onClick={handleReset}>← Back to Form</button>
            </div>
          </div>
        )}

        {phase === "compare" && (
          <div>
            <div className="result-box success">
              {schedules.length} complete weekly schedule alternative(s) generated for {cycle?.branch_city},{" "}
              week of {cycle?.week_start}.
            </div>
            <div className="scenario-grid">
              {schedules.map((s) => (
                <ScheduleCard
                  key={s.schedule_id}
                  schedule={s}
                  isSelected={s.status === "selected"}
                  selecting={selectingId === s.schedule_id}
                  onViewDetails={setDetailSchedule}
                  onSelect={handleSelect}
                />
              ))}
            </div>
            {schedules.some((s) => s.status === "selected") && (
              <div>
                <div className="wizard-actions" style={{ justifyContent: "flex-end" }}>
                  <a
                    className="primary-btn"
                    style={{ marginTop: 0, textDecoration: "none", display: "inline-block" }}
                    href={`/weekly-schedules/${schedules.find((s) => s.status === "selected").schedule_id}/export`}
                  >
                    ⬇ Export Selected Schedule (shifts.csv)
                  </a>
                </div>
                <p className="wizard-step-intro" style={{ textAlign: "right" }}>
                  Same column format as the historical shifts.csv. Download it, edit manually if needed, and it
                  will be ready to upload for Virtual Shift Simulation in a future step.
                </p>
              </div>
            )}
            <div className="wizard-actions" style={{ justifyContent: "flex-start", borderTop: "none", paddingTop: 0 }}>
              <button type="button" className="secondary-btn" onClick={handleReset}>← Generate Another</button>
            </div>
          </div>
        )}

        {detailSchedule && (
          <div className="modal-overlay" onClick={() => setDetailSchedule(null)}>
            <div className="modal-panel modal-panel-wide" onClick={(e) => e.stopPropagation()}>
              <div className="section-heading">
                <div><h2>{detailSchedule.label}</h2></div>
                <button className="modal-close" onClick={() => setDetailSchedule(null)} title="Close" style={{ position: "static", flexShrink: 0 }}>✕</button>
              </div>
              <ScheduleDetail schedule={detailSchedule} onBack={() => setDetailSchedule(null)} />
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
