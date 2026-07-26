import { useState, useRef } from "react";
import DevWeeklyPerformanceImport from "./DevWeeklyPerformanceImport";

/**
 * "Shift Submissions" page (Step 11): managers upload a weekly availability
 * CSV, review a validation summary, and confirm before the data becomes
 * usable by the Recommendation Engine. Modeled as a modal, matching this
 * app's existing "page-like modal" navigation pattern (EmployeeSection,
 * WeeklyScheduleModal) rather than introducing a client-side router.
 */
export default function ShiftSubmissionsModal({ onClose, onConfirmed }) {
  const [stage, setStage] = useState("upload"); // upload | review | confirmed | error
  const [file, setFile] = useState(null);
  const [uploadedBy, setUploadedBy] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [batch, setBatch] = useState(null);
  const [error, setError] = useState(null);
  const [confirming, setConfirming] = useState(false);
  const inputRef = useRef(null);

  const handleFileChange = (e) => {
    const selected = e.target.files?.[0] ?? null;
    setFile(selected);
    setError(null);
  };

  const handleUpload = async (e) => {
    e.preventDefault();
    if (!file) return;
    setSubmitting(true);
    setError(null);

    try {
      const formData = new FormData();
      formData.append("file", file);
      if (uploadedBy.trim()) formData.append("uploaded_by", uploadedBy.trim());

      const res = await fetch("/shift-submissions/upload", { method: "POST", body: formData });
      const data = await res.json();

      if (res.ok) {
        setBatch(data);
        setStage("review");
      } else if (res.status === 409) {
        setError(`This file was already uploaded, on ${data.previously_uploaded_at}.`);
      } else {
        setError(data.errors ? data.errors.join(" · ") : (data.error || `Server error ${res.status}`));
      }
    } catch (err) {
      setError(`Could not reach server: ${err.message}`);
    } finally {
      setSubmitting(false);
    }
  };

  const handleConfirm = async () => {
    if (!batch) return;
    setConfirming(true);
    setError(null);
    try {
      const res = await fetch(`/shift-submissions/${batch.batch_id}/confirm`, { method: "POST" });
      const data = await res.json();
      if (res.ok) {
        // A caller that wants to own what happens next (close the dialog,
        // refresh its own list, auto-select the file) provides onConfirmed
        // and we defer to it entirely rather than showing our own
        // "confirmed" screen first -- avoids a screen the caller is about
        // to unmount anyway. Only fall back to the local confirmed screen
        // when used standalone, with no onConfirmed handler.
        if (onConfirmed) {
          onConfirmed(data);
        } else {
          setBatch(data);
          setStage("confirmed");
        }
      } else {
        setError(data.error || `Server error ${res.status}`);
      }
    } catch (err) {
      setError(`Could not reach server: ${err.message}`);
    } finally {
      setConfirming(false);
    }
  };

  const handleStartOver = () => {
    setStage("upload");
    setFile(null);
    setBatch(null);
    setError(null);
    if (inputRef.current) inputRef.current.value = "";
  };

  const availabilityRows = batch?.availability_summary
    ? Object.entries(batch.availability_summary)
    : [];

  return (
    <div className="modal-overlay" onClick={onClose}>
      <div className="modal-panel modal-panel-wide" onClick={(e) => e.stopPropagation()}>
        <div className="section-heading">
          <div>
            <h2>Shift Requests</h2>
            <p>Upload a Shift Requests file with employee availability for the upcoming week.</p>
          </div>
          <button className="modal-close" onClick={onClose} title="Close" style={{ position: "static", flexShrink: 0 }}>✕</button>
        </div>

        <div className="wizard-steps">
          {[
            { n: 1, label: "Upload" },
            { n: 2, label: "Review" },
            { n: 3, label: "Confirmed" },
          ].map((s, i) => {
            const stageIndex = { upload: 0, review: 1, confirmed: 2 }[stage];
            const state = i < stageIndex ? "done" : i === stageIndex ? "active" : "";
            return (
              <div key={s.n} className={`wizard-step ${state}`}>
                <span className="wizard-step-num">{i < stageIndex ? "✓" : s.n}</span>
                <span className="wizard-step-label">{s.label}</span>
              </div>
            );
          })}
        </div>

        {error && <div className="result-box error">{error}</div>}

        {stage === "upload" && (
          <form className="emp-form" onSubmit={handleUpload}>
            <div className="emp-form-grid">
              <label>
                CSV File
                <input
                  ref={inputRef}
                  type="file"
                  accept=".csv"
                  required
                  onChange={handleFileChange}
                />
              </label>
              <label>
                Uploaded By <span style={{ fontWeight: 400, color: "var(--muted)" }}>(optional)</span>
                <input
                  type="text"
                  placeholder="e.g. Shift Manager"
                  value={uploadedBy}
                  onChange={(e) => setUploadedBy(e.target.value)}
                />
              </label>
            </div>
            <p className="wizard-step-intro" style={{ marginTop: 12 }}>
              Expected columns: <code>employee_id, date, shift_type, available</code>
            </p>
            <button className="primary-btn" type="submit" disabled={!file || submitting} style={{ marginTop: 8 }}>
              {submitting ? "Uploading…" : "Upload"}
            </button>
          </form>
        )}

        {stage === "review" && batch && (
          <div>
            <div className="wf-stat-grid">
              <div className="wf-stat-tile" style={{ "--accent-color": "#2563eb" }}>
                <span className="wf-stat-value">{batch.total_employees_submitted}</span>
                <span className="wf-stat-label">Employees Submitted</span>
              </div>
              <div className="wf-stat-tile" style={{ "--accent-color": "#d97706" }}>
                <span className="wf-stat-value">{batch.missing_employees_count}</span>
                <span className="wf-stat-label">Missing Employees</span>
              </div>
              <div className="wf-stat-tile" style={{ "--accent-color": "#dc2626" }}>
                <span className="wf-stat-value">{batch.duplicates_in_file}</span>
                <span className="wf-stat-label">Duplicate Rows</span>
              </div>
              <div className="wf-stat-tile" style={{ "--accent-color": "#7c3aed" }}>
                <span className="wf-stat-value">{batch.rows_invalid}</span>
                <span className="wf-stat-label">Invalid Rows</span>
              </div>
            </div>

            <div className="dash-grid" style={{ marginTop: 20 }}>
              <div className="dash-panel">
                <p className="dash-panel-title">Availability Summary</p>
                {availabilityRows.length === 0 ? (
                  <div className="dash-no-data">No valid rows to summarize</div>
                ) : (
                  <div className="wf-import-list">
                    {availabilityRows.map(([key, counts]) => (
                      <div key={key} className="wf-import-row" style={{ gridTemplateColumns: "1.6fr 1fr 1fr" }}>
                        <span className="wf-import-date">{key}</span>
                        <span>{counts.available} available</span>
                        <span>{counts.unavailable} unavailable</span>
                      </div>
                    ))}
                  </div>
                )}
              </div>

              <div className="dash-panel">
                <p className="dash-panel-title">Missing Employees</p>
                {batch.missing_employees.length === 0 ? (
                  <div className="dash-no-data">Every active employee submitted availability</div>
                ) : (
                  <div className="wf-employee-list">
                    {batch.missing_employees.map((e) => (
                      <div key={e.employee_id} className="wf-employee-row">
                        <span className="wf-employee-name">{e.full_name}</span>
                      </div>
                    ))}
                  </div>
                )}
              </div>

              {batch.invalid_rows.length > 0 && (
                <div className="dash-panel dash-panel-full">
                  <p className="dash-panel-title">Invalid Rows</p>
                  <div className="wf-employee-list">
                    {batch.invalid_rows.map((r) => (
                      <div key={r.row} className="wf-employee-row">
                        <span className="wf-employee-name">Row {r.row}</span>
                        <span className="wf-employee-metric">{r.errors.join(", ")}</span>
                      </div>
                    ))}
                  </div>
                </div>
              )}
            </div>

            <div className="wizard-actions">
              <button type="button" className="secondary-btn" onClick={handleStartOver} disabled={confirming}>
                ← Upload a Different File
              </button>
              <button type="button" className="primary-btn" style={{ marginTop: 0 }} onClick={handleConfirm} disabled={confirming}>
                {confirming ? "Confirming…" : "Confirm Upload"}
              </button>
            </div>
          </div>
        )}

        {stage === "confirmed" && batch && (
          <div>
            <div className="result-box success">
              Confirmed. {batch.stored_count} availability record(s) for the week of {batch.week} are now
              usable by the Recommendation Engine.
            </div>
            <div className="wizard-actions" style={{ justifyContent: "flex-end", borderTop: "none", paddingTop: 0 }}>
              <button type="button" className="secondary-btn" onClick={handleStartOver}>
                Upload Another
              </button>
              <button type="button" className="primary-btn" style={{ marginTop: 0 }} onClick={onClose}>
                Done
              </button>
            </div>
          </div>
        )}

        <DevWeeklyPerformanceImport />
      </div>
    </div>
  );
}
