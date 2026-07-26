import { useEffect, useState } from "react";
import ScheduleComparisonCards from "./ScheduleComparisonCards";
import ShiftSubmissionsModal from "./ShiftSubmissionsModal";

function getBranchCity(b) {
  return b.branch_city ?? b.city ?? "";
}

function formatUploadedAt(iso) {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "";
  return d.toLocaleDateString(undefined, { month: "short", day: "numeric", year: "numeric" });
}

export default function WeeklyPlanningPage({ onRunSimulation }) {
  const [branches, setBranches] = useState([]);
  const [files, setFiles] = useState([]);
  const [branchId, setBranchId] = useState("");
  const [batchId, setBatchId] = useState("");
  const [phase, setPhase] = useState("form"); // form | generating | compare | error
  const [error, setError] = useState(null);
  const [cycle, setCycle] = useState(null);
  const [schedules, setSchedules] = useState([]);
  const [selectingId, setSelectingId] = useState(null);
  const [detailSchedule, setDetailSchedule] = useState(null);
  const [uploadOpen, setUploadOpen] = useState(false);

  const loadFiles = () => {
    fetch("/shift-submissions").then((r) => r.json()).then((d) => {
      const sorted = (d.batches ?? [])
        .slice()
        .sort((a, b) => (b.uploaded_at ?? "").localeCompare(a.uploaded_at ?? ""));
      setFiles(sorted);
    }).catch(() => {});
  };

  useEffect(() => {
    fetch("/branches").then((r) => r.json()).then((d) => setBranches(d.branches ?? [])).catch(() => {});
    loadFiles();
  }, []);

  const handleUploadClose = () => {
    setUploadOpen(false);
    loadFiles();
  };

  const handleUploadConfirmed = (confirmedBatch) => {
    setUploadOpen(false);
    loadFiles();
    setBatchId(confirmedBatch.batch_id);
  };

  const handleGenerate = async (e) => {
    e.preventDefault();
    if (!branchId || !batchId) return;
    setPhase("generating");
    setError(null);
    try {
      const res = await fetch("/weekly-schedules/generate", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ branch_id: Number(branchId), submission_batch_id: batchId }),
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
        setSchedules((prev) => prev.map((s) => ({ ...s, status: s.schedule_id === schedule.schedule_id ? "selected" : "candidate" })));
      } else {
        setError(data.error || `Server error ${res.status}`);
      }
    } catch (err) {
      setError(`Could not reach server: ${err.message}`);
    } finally {
      setSelectingId(null);
    }
  };

  return (
    <div className="page-shell">
      <div className="page-header">
        <div>
          <h1>Weekly Planning</h1>
          <p>Generate exactly two Planning Engine alternatives -- Optimal Balanced and Financial Balanced -- and compare them side by side.</p>
        </div>
      </div>

      {phase === "form" && (
        <form className="planning-form" onSubmit={handleGenerate}>
          <label>
            Branch
            <select required value={branchId} onChange={(e) => setBranchId(e.target.value)}>
              <option value="">Select branch…</option>
              {branches.map((b) => <option key={b.branch_id} value={b.branch_id}>{getBranchCity(b)}</option>)}
            </select>
          </label>
          <div className="shift-requests-picker">
            <div className="shift-requests-picker-header">
              <span>Shift Requests File</span>
              <button type="button" className="secondary-btn shift-requests-upload-btn" onClick={() => setUploadOpen(true)}>
                + Upload New File
              </button>
            </div>

            {files.length === 0 ? (
              <p className="wizard-step-intro">
                No Shift Requests files yet — upload one to get started.
              </p>
            ) : (
              <div className="shift-requests-list">
                {files.map((f) => {
                  const isConfirmed = f.status === "confirmed";
                  const selected = f.batch_id === batchId;
                  const branchMatch = !branchId || f.branch_breakdown?.some((b) => String(b.branch_id) === String(branchId));
                  return (
                    <button
                      type="button"
                      key={f.batch_id}
                      disabled={!isConfirmed}
                      className={`shift-requests-file-card${selected ? " shift-requests-file-card-selected" : ""}${!isConfirmed ? " shift-requests-file-card-disabled" : ""}`}
                      onClick={() => isConfirmed && setBatchId(f.batch_id)}
                    >
                      <div className="shift-requests-file-row">
                        <span className="shift-requests-file-name">{f.filename || "Shift Requests file"}</span>
                        <span className={`shift-requests-badge ${isConfirmed ? "shift-requests-badge-success" : "shift-requests-badge-pending"}`}>
                          {isConfirmed ? "Confirmed" : "Pending"}
                        </span>
                      </div>
                      <div className="shift-requests-file-meta">
                        <span>Week of {f.week ?? "—"}</span>
                        <span>{f.request_count ?? f.stored_count ?? 0} requests</span>
                        <span>{f.total_employees_submitted ?? 0} employees</span>
                        {f.uploaded_at && <span>Uploaded {formatUploadedAt(f.uploaded_at)}</span>}
                      </div>
                      <div className="shift-requests-file-branches">
                        {(f.branch_breakdown ?? []).length === 0 && (
                          <span className="shift-requests-badge shift-requests-badge-warning">No branch data</span>
                        )}
                        {(f.branch_breakdown ?? []).map((b) => (
                          <span key={b.branch_id ?? "unknown"} className="shift-requests-badge shift-requests-badge-branch">
                            {b.branch_city ?? "Unknown branch"} · {b.employee_count}
                          </span>
                        ))}
                      </div>
                      {!isConfirmed && (
                        <div className="shift-requests-file-warning">
                          ⚠ Not yet confirmed — finish reviewing this file before it can be used
                        </div>
                      )}
                      {isConfirmed && !branchMatch && (
                        <div className="shift-requests-file-warning">
                          ⚠ No shift requests from the selected branch in this file
                        </div>
                      )}
                    </button>
                  );
                })}
              </div>
            )}
          </div>

          <button className="primary-btn" type="submit" disabled={!branchId || !batchId}>
            ▶ Generate Schedule Alternatives
          </button>
        </form>
      )}

      {uploadOpen && (
        <ShiftSubmissionsModal onClose={handleUploadClose} onConfirmed={handleUploadConfirmed} />
      )}

      {phase === "generating" && (
        <div className="sim-progress">
          <div className="sim-progress-row sim-progress-active">
            <span className="sim-progress-icon"><span className="sim-spinner" /></span>
            <span className="sim-progress-label">Running the Planning Engine…</span>
          </div>
        </div>
      )}

      {phase === "error" && (
        <div>
          <div className="result-box error">{error}</div>
          <button type="button" className="secondary-btn" onClick={() => setPhase("form")}>← Back to Form</button>
        </div>
      )}

      {phase === "compare" && (
        <div>
          <div className="result-box success">
            {schedules.length} alternative(s) generated for {cycle?.branch_city}, week of {cycle?.week_start}.
          </div>
          <ScheduleComparisonCards
            schedules={schedules}
            onSelect={handleSelect}
            onViewDetails={setDetailSchedule}
            onRunSimulation={onRunSimulation}
            selectingId={selectingId}
          />
          <button type="button" className="secondary-btn" style={{ marginTop: 16 }} onClick={() => setPhase("form")}>
            ← Generate Another
          </button>
        </div>
      )}

      {detailSchedule && (
        <div className="modal-overlay" onClick={() => setDetailSchedule(null)}>
          <div className="modal-panel modal-panel-wide" onClick={(e) => e.stopPropagation()}>
            <div className="section-heading">
              <div><h2>{detailSchedule.label}</h2></div>
              <button className="modal-close" onClick={() => setDetailSchedule(null)} style={{ position: "static" }}>✕</button>
            </div>
            <div className="emp-table-wrap">
              <table className="emp-table">
                <thead>
                  <tr><th>Date</th><th>Shift</th><th>Required</th><th>Assigned</th><th>Team Score</th><th>Status</th></tr>
                </thead>
                <tbody>
                  {detailSchedule.shifts.map((s) => (
                    <tr key={`${s.date}-${s.shift_type}`}>
                      <td>{s.day_of_week}, {s.date}</td>
                      <td>{s.shift_type}</td>
                      <td>{s.required_employee_count}</td>
                      <td>{s.assigned_employees.map((e) => e.full_name).join(", ") || "—"}</td>
                      <td>{s.team_score}</td>
                      <td><span className={`staffing-status staffing-status-${s.staffing_status}`}>{s.staffing_status}</span></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
