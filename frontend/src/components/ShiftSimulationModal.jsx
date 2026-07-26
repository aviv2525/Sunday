import { useState, useRef } from "react";

/**
 * Virtual Shift Simulation "page" (Step 13): evaluates an already-built
 * weekly schedule -- either a raw shifts.csv upload or an existing
 * WeeklyScheduleRecommendation -- deterministically, no LLM/ML. Both entry
 * points hit the same backend pipeline (services/virtual_shift_simulation_
 * service.py converts a schedule_id into the exact same CSV bytes an
 * upload would produce), so this modal is deliberately agnostic about
 * where the schedule came from.
 */
export default function ShiftSimulationModal({ selectedScheduleId, latestCycle, onClose }) {
  const [phase, setPhase] = useState("choose"); // choose | running | corrections | conflicts | report | error
  const [file, setFile] = useState(null);
  const [error, setError] = useState(null);
  const [result, setResult] = useState(null);
  const [approvedIds, setApprovedIds] = useState([]);
  const [resolving, setResolving] = useState(false);
  const inputRef = useRef(null);

  const runUpload = async (e) => {
    e.preventDefault();
    if (!file) return;
    setPhase("running");
    setError(null);
    try {
      const formData = new FormData();
      formData.append("file", file);
      const res = await fetch("/virtual-shift-simulation/run", { method: "POST", body: formData });
      const data = await res.json();
      handleRunResponse(res, data);
    } catch (err) {
      setError(`Could not reach server: ${err.message}`);
      setPhase("error");
    }
  };

  const runFromSchedule = async () => {
    if (!selectedScheduleId) return;
    setPhase("running");
    setError(null);
    try {
      const res = await fetch(`/virtual-shift-simulation/run-from-schedule/${selectedScheduleId}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({}),
      });
      const data = await res.json();
      handleRunResponse(res, data);
    } catch (err) {
      setError(`Could not reach server: ${err.message}`);
      setPhase("error");
    }
  };

  const phaseForStatus = (status) => {
    if (status === "needs_correction") return "corrections";
    if (status === "pending_confirmation") return "conflicts";
    return "report";
  };

  const handleRunResponse = (res, data) => {
    if (res.ok) {
      setResult(data);
      setApprovedIds([]);
      setPhase(phaseForStatus(data.status));
    } else {
      setError(data.errors ? data.errors.join(" · ") : (data.error || `Server error ${res.status}`));
      setPhase("error");
    }
  };

  const applyCorrections = async (payload) => {
    setResolving(true);
    setError(null);
    try {
      const res = await fetch(`/virtual-shift-simulation/${result.simulation_id}/apply-corrections`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const data = await res.json();
      if (res.ok) {
        setResult(data);
        if (data.status === "cancelled") setPhase("choose");
        else setPhase(phaseForStatus(data.status));
      } else {
        setError(data.errors ? data.errors.join(" · ") : (data.error || `Server error ${res.status}`));
      }
    } catch (err) {
      setError(`Could not reach server: ${err.message}`);
    } finally {
      setResolving(false);
    }
  };

  const toggleApproved = (conflictId) => {
    setApprovedIds((prev) => prev.includes(conflictId) ? prev.filter((id) => id !== conflictId) : [...prev, conflictId]);
  };

  const resolve = async (ids, cancel = false) => {
    setResolving(true);
    setError(null);
    try {
      const res = await fetch(`/virtual-shift-simulation/${result.simulation_id}/resolve`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(cancel ? { cancel: true } : { approve_conflict_ids: ids }),
      });
      const data = await res.json();
      if (res.ok) {
        setResult(data);
        if (data.status === "completed") setPhase("report");
        else if (data.status === "cancelled") setPhase("choose");
        else setApprovedIds(data.approved_conflict_ids ?? []);
      } else {
        setError(data.error || `Server error ${res.status}`);
      }
    } catch (err) {
      setError(`Could not reach server: ${err.message}`);
    } finally {
      setResolving(false);
    }
  };

  const handleReset = () => {
    setPhase("choose");
    setFile(null);
    setResult(null);
    setError(null);
    setApprovedIds([]);
    if (inputRef.current) inputRef.current.value = "";
  };

  const allConflictIds = result?.availability_conflicts?.map((c) => c.conflict_id) ?? [];
  const unapproved = allConflictIds.filter((id) => !approvedIds.includes(id));

  return (
    <div className="modal-overlay" onClick={onClose}>
      <div className="modal-panel modal-panel-wide" onClick={(e) => e.stopPropagation()}>
        <div className="section-heading">
          <div>
            <h2>Virtual Shift Simulation</h2>
            <p>Evaluate a weekly schedule's predicted business outcome before publishing it.</p>
          </div>
          <button className="modal-close" onClick={onClose} title="Close" style={{ position: "static", flexShrink: 0 }}>✕</button>
        </div>

        {error && <div className="result-box error">{error}</div>}

        {phase === "choose" && (
          <div>
            {selectedScheduleId && (
              <div className="dash-panel dash-panel-full" style={{ marginBottom: 16 }}>
                <p className="dash-panel-title">Simulate the Selected Weekly Schedule</p>
                <p className="wizard-step-intro">
                  {latestCycle?.branch_city}, week of {latestCycle?.week_start} — schedule {selectedScheduleId}
                </p>
                <button className="primary-btn" style={{ marginTop: 8 }} onClick={runFromSchedule}>
                  ▶ Simulate Selected Schedule
                </button>
              </div>
            )}
            <form className="emp-form" onSubmit={runUpload}>
              <label>
                Upload shifts.csv
                <input
                  ref={inputRef}
                  type="file"
                  accept=".csv"
                  required
                  onChange={(e) => setFile(e.target.files?.[0] ?? null)}
                />
              </label>
              <p className="wizard-step-intro" style={{ marginTop: 12 }}>
                Same format as the historical shifts.csv (and the Planning Engine's export) — hand-edited or
                created from scratch, it doesn't matter to the simulator.
              </p>
              <button className="primary-btn" type="submit" disabled={!file} style={{ marginTop: 8 }}>
                ▶ Upload &amp; Simulate
              </button>
            </form>
          </div>
        )}

        {phase === "running" && (
          <div className="sim-progress">
            <div className="sim-progress-row sim-progress-active">
              <span className="sim-progress-icon"><span className="sim-spinner" /></span>
              <span className="sim-progress-label">Validating and simulating the schedule…</span>
            </div>
          </div>
        )}

        {phase === "corrections" && result && (
          <div>
            <div className="result-box error">
              {result.unknown_employee_errors.length} employee(s) in this file couldn't be identified — these
              block the simulation entirely, since a wrong headcount would make every prediction meaningless.
              Accept a suggested correction below, or cancel and fix the CSV by hand.
            </div>
            <div className="wf-employee-list">
              {result.unknown_employee_errors.map((issue) => {
                const isApplied = Object.prototype.hasOwnProperty.call(result.applied_corrections ?? {}, String(issue.row));
                return (
                  <div key={issue.row} className="wf-employee-row" style={{ alignItems: "flex-start", flexDirection: "column", gap: 6 }}>
                    <span>
                      <span className="wf-employee-name">Row {issue.row}</span> — {issue.message}
                    </span>
                    {isApplied ? (
                      <span className="result-box success" style={{ margin: 0, padding: "4px 10px" }}>
                        ✓ Corrected to employee {result.applied_corrections[String(issue.row)]}
                      </span>
                    ) : issue.suggested_employee_id ? (
                      <button
                        type="button"
                        className="secondary-btn"
                        disabled={resolving}
                        onClick={() => applyCorrections({ corrections: { [issue.row]: issue.suggested_employee_id } })}
                      >
                        Accept "{issue.suggested_full_name}"
                      </button>
                    ) : (
                      <span className="wizard-step-intro" style={{ margin: 0 }}>No suggestion available — fix the CSV and re-upload.</span>
                    )}
                  </div>
                );
              })}
            </div>
            <div className="wizard-actions">
              <button type="button" className="secondary-btn" onClick={() => applyCorrections({ cancel: true })} disabled={resolving}>
                Cancel &amp; Edit CSV Manually
              </button>
              <button
                type="button"
                className="primary-btn"
                style={{ marginTop: 0 }}
                onClick={() => applyCorrections({ accept_all_suggestions: true })}
                disabled={resolving || !result.unknown_employee_errors.some((i) => i.suggested_employee_id)}
              >
                Accept All Suggestions &amp; Continue
              </button>
            </div>
          </div>
        )}

        {phase === "conflicts" && result && (
          <div>
            <div className="result-box info">
              {result.availability_conflicts.length} assignment(s) don't match confirmed shift-submission
              availability. Review each conflict below, then approve them (individually or all at once) to
              continue the simulation, or cancel to go back and adjust the schedule.
            </div>
            <div className="wf-employee-list">
              {result.availability_conflicts.map((c) => (
                <div key={c.conflict_id} className="wf-employee-row" style={{ alignItems: "flex-start" }}>
                  <label style={{ display: "flex", gap: 8, alignItems: "flex-start", cursor: "pointer" }}>
                    <input
                      type="checkbox"
                      checked={approvedIds.includes(c.conflict_id)}
                      onChange={() => toggleApproved(c.conflict_id)}
                    />
                    <span>
                      <span className="wf-employee-name">{c.employee_name}</span> — {c.date} ({c.shift_type}):{" "}
                      {c.reason}
                    </span>
                  </label>
                </div>
              ))}
            </div>
            <div className="wizard-actions">
              <button type="button" className="secondary-btn" onClick={() => resolve([], true)} disabled={resolving}>
                Cancel Simulation
              </button>
              <div style={{ display: "flex", gap: 8 }}>
                <button
                  type="button"
                  className="secondary-btn"
                  onClick={() => resolve(approvedIds)}
                  disabled={resolving || approvedIds.length === 0}
                >
                  Continue with {approvedIds.length} Approved
                </button>
                <button
                  type="button"
                  className="primary-btn"
                  style={{ marginTop: 0 }}
                  onClick={() => resolve(allConflictIds)}
                  disabled={resolving}
                >
                  Approve All &amp; Continue
                </button>
              </div>
            </div>
            {unapproved.length > 0 && approvedIds.length > 0 && (
              <p className="wizard-step-intro">{unapproved.length} conflict(s) still need approval before the simulation can run.</p>
            )}
          </div>
        )}

        {phase === "report" && result && (
          <SimulationReport result={result} onReset={handleReset} />
        )}

        {phase === "error" && (
          <div className="wizard-actions" style={{ justifyContent: "flex-end", borderTop: "none", paddingTop: 0 }}>
            <button type="button" className="secondary-btn" onClick={handleReset}>← Back</button>
          </div>
        )}
      </div>
    </div>
  );
}

function TraceabilityStrip({ result }) {
  const fromSchedule = result.source === "schedule_export";
  return (
    <div className="sim-trace-strip">
      <span><strong>Simulation</strong> {result.simulation_id}</span>
      {fromSchedule ? (
        <>
          <span>·</span>
          <span><strong>Schedule</strong> {result.source_schedule_id}</span>
          {result.source_scheduling_cycle_id && (
            <>
              <span>·</span>
              <span><strong>Cycle</strong> {result.source_scheduling_cycle_id}</span>
            </>
          )}
          {result.source_submission_batch_id && (
            <>
              <span>·</span>
              <span><strong>Shift Requests batch</strong> {result.source_submission_batch_id.slice(0, 12)}…</span>
            </>
          )}
        </>
      ) : (
        <>
          <span>·</span>
          <span><strong>Source</strong> uploaded file ({result.filename})</span>
        </>
      )}
    </div>
  );
}

function SimulationReport({ result, onReset }) {
  return (
    <div>
      <TraceabilityStrip result={result} />
      <div className="result-box success">
        Simulation complete — {result.rows_valid} valid assignment(s) across {result.shifts.length} shift(s),
        {" "}{result.branch_ids.join(", ")} branch(es), week of {result.week_start}.
      </div>

      <div className="wf-stat-grid" style={{ marginBottom: 16 }}>
        <div className="wf-stat-tile" style={{ "--accent-color": "#2563eb" }}>
          <span className="wf-stat-value">{result.overall_simulation_score}</span>
          <span className="wf-stat-label">Overall Simulation Score</span>
        </div>
        <div className="wf-stat-tile" style={{ "--accent-color": "#059669" }}>
          <span className="wf-stat-value">₪{Number(result.predicted_weekly_sales_ils).toLocaleString()}</span>
          <span className="wf-stat-label">Predicted Weekly Sales</span>
        </div>
        <div className="wf-stat-tile" style={{ "--accent-color": "#7c3aed" }}>
          <span className="wf-stat-value">{result.team_performance_score}</span>
          <span className="wf-stat-label">Team Performance</span>
        </div>
        <div className="wf-stat-tile" style={{ "--accent-color": "#0891b2" }}>
          <span className="wf-stat-value">{result.team_chemistry_score ?? "—"}</span>
          <span className="wf-stat-label">Team Chemistry</span>
        </div>
        <div className="wf-stat-tile" style={{ "--accent-color": "#d97706" }}>
          <span className="wf-stat-value">{result.staffing_coverage_percentage}%</span>
          <span className="wf-stat-label">Staffing Coverage</span>
        </div>
        <div className="wf-stat-tile" style={{ "--accent-color": "#dc2626" }}>
          <span className="wf-stat-value">{result.burnout_risk_score}</span>
          <span className="wf-stat-label">Burnout / Workload Risk</span>
        </div>
      </div>

      {result.warnings?.length > 0 && (
        <div className="result-box info">
          {result.warnings.length} warning(s): {result.warnings.slice(0, 3).map((w) => w.message).join(" · ")}
          {result.warnings.length > 3 && ` (+${result.warnings.length - 3} more)`}
        </div>
      )}

      <div className="dash-grid" style={{ marginBottom: 16 }}>
        <div className="dash-panel dash-panel-full">
          <p className="dash-panel-title">High-Risk Shifts ({result.high_risk_shifts.length})</p>
          {result.high_risk_shifts.length === 0 ? (
            <div className="dash-no-data">No high-risk shifts identified</div>
          ) : (
            <div className="wf-import-list">
              {result.high_risk_shifts.map((s) => (
                <div key={`${s.date}-${s.shift_type}`} className="wf-import-row" style={{ gridTemplateColumns: "1.4fr 1fr 1fr 1fr" }}>
                  <span className="wf-import-date">{s.date} ({s.day_of_week})</span>
                  <span>{s.shift_type}, {s.branch_city}</span>
                  <span className={`staffing-status staffing-status-${s.staffing_status}`}>{s.staffing_status}</span>
                  {s.has_burnout_risk_employee && <span className="risk-flag">burnout risk</span>}
                </div>
              ))}
            </div>
          )}
        </div>
      </div>

      <p className="dash-panel-title">Employee Workload Distribution</p>
      <div className="emp-table-wrap" style={{ marginBottom: 20 }}>
        <table className="emp-table">
          <thead>
            <tr>
              <th>Employee</th><th>Shifts</th><th>Hours</th><th>Morning</th><th>Evening</th>
              <th>Weekend</th><th>Consecutive Days</th><th>Burnout</th>
            </tr>
          </thead>
          <tbody>
            {result.employee_workload_distribution.map((w) => (
              <tr key={w.employee_id}>
                <td>{w.full_name}</td>
                <td>{w.assigned_shifts}</td>
                <td>{w.total_hours_worked}h</td>
                <td>{w.morning_shifts}</td>
                <td>{w.evening_shifts}</td>
                <td>{w.weekend_shifts}</td>
                <td>{w.longest_consecutive_days}</td>
                <td>{w.burnout_high_risk ? <span className="risk-flag">{w.burnout_score}</span> : w.burnout_score}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <p className="dash-panel-title">How Each Metric Was Calculated</p>
      <div className="wizard-review-card">
        {Object.entries(result.explanations).map(([key, text]) => (
          <div key={key} className="wizard-review-row" style={{ flexDirection: "column", alignItems: "flex-start", gap: 4 }}>
            <strong>{key.replace(/_/g, " ")}</strong>
            <span style={{ color: "var(--muted)", fontSize: 13 }}>{text}</span>
          </div>
        ))}
      </div>

      <div className="wizard-actions" style={{ justifyContent: "flex-end" }}>
        <button type="button" className="secondary-btn" onClick={onReset}>← Run Another Simulation</button>
      </div>
    </div>
  );
}
