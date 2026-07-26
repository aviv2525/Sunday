import { useState } from "react";

/**
 * Temporary, development-only manual trigger for the existing Weekly
 * Performance import (Step 8): calls the same POST /weekly-performance/import
 * endpoint and services/weekly_performance_service.py that n8n calls in
 * production -- no separate import flow, no duplicated backend logic. Exists
 * purely so the Digital Twin recalculation can be exercised and visually
 * verified from the browser without waiting on n8n. Gated behind
 * VITE_ENABLE_DEV_IMPORT (or Vite's own import.meta.env.DEV) so it never
 * shows in a normal production build.
 */
const ENABLE_DEV_IMPORT =
  import.meta.env.DEV || import.meta.env.VITE_ENABLE_DEV_IMPORT === "true";

const TWIN_COLUMNS = [
  { field: "sales_readiness_score", label: "Sales readiness" },
  { field: "reliability_score", label: "Reliability" },
  { field: "customer_service_score", label: "Customer service" },
  { field: "overall_twin_score", label: "Overall score" },
  { field: "profile_confidence", label: "Confidence" },
];

function formatValue(field, value) {
  if (value === null || value === undefined) return "—";
  return field === "profile_confidence" ? value.toFixed(2) : value.toFixed(1);
}

function errorLabel(entry) {
  if (entry.row !== undefined) return `Row ${entry.row}`;
  if (entry.employee_id !== undefined) return `Employee ${entry.employee_id}`;
  return "Error";
}

export default function DevWeeklyPerformanceImport() {
  const [file, setFile] = useState(null);
  const [fileError, setFileError] = useState(null);
  const [submitting, setSubmitting] = useState(false);
  const [result, setResult] = useState(null);
  const [rejected, setRejected] = useState(null);
  const [error, setError] = useState(null);
  const [errorsOpen, setErrorsOpen] = useState(false);
  const [liveTwins, setLiveTwins] = useState({});
  const [refreshingId, setRefreshingId] = useState(null);

  if (!ENABLE_DEV_IMPORT) return null;

  const resetOutcome = () => {
    setResult(null);
    setRejected(null);
    setError(null);
    setErrorsOpen(false);
    setLiveTwins({});
  };

  const handleFileChange = (e) => {
    const selected = e.target.files?.[0] ?? null;
    resetOutcome();
    if (!selected) {
      setFile(null);
      setFileError(null);
      return;
    }
    if (!selected.name.toLowerCase().endsWith(".csv")) {
      setFile(null);
      setFileError("Please select a .csv file.");
      return;
    }
    setFile(selected);
    setFileError(null);
  };

  const handleUpload = async () => {
    if (!file || submitting) return;
    setSubmitting(true);
    resetOutcome();

    try {
      const formData = new FormData();
      formData.append("file", file);
      // No Content-Type set here on purpose -- the browser generates the
      // correct multipart boundary for a FormData body.
      const res = await fetch("/weekly-performance/import", { method: "POST", body: formData });
      const data = await res.json().catch(() => null);

      if (!data) {
        setError(`Server error ${res.status}`);
      } else if (res.status === 409) {
        setError(
          `This file was already imported (at ${data.previously_processed_at ?? "an earlier time"}).`
        );
      } else if (data.status === "rejected") {
        setRejected(data);
      } else if (res.ok) {
        setResult(data);
      } else {
        setError(data.error || `Server error ${res.status}`);
      }
    } catch (err) {
      setError(`Could not reach server: ${err.message}`);
    } finally {
      setSubmitting(false);
    }
  };

  const handleRefreshEmployee = async (employeeId) => {
    setRefreshingId(employeeId);
    try {
      const res = await fetch(`/employees/${employeeId}/twin`);
      const data = await res.json();
      if (res.ok) {
        setLiveTwins((prev) => ({ ...prev, [employeeId]: data.digital_twin }));
      }
    } catch {
      // Best-effort re-verification only -- a failed refresh doesn't change
      // the already-displayed import result.
    } finally {
      setRefreshingId(null);
    }
  };

  const hasWarning =
    !!result && (result.rows_rejected > 0 || result.duplicates_skipped > 0 || result.twins_updated === 0);
  const isSuccess = !!result && result.rows_processed > 0 && result.twins_updated > 0;
  const panelClass = !result ? "" : hasWarning ? "warning" : isSuccess ? "success" : "info";

  return (
    <div className="dev-import-card">
      <div className="dev-import-header">
        <div>
          <div className="dev-import-title-row">
            <h3>Development: Weekly Performance Import</h3>
            <span className="dev-only-badge">DEV ONLY</span>
          </div>
          <p>Manually upload a completed weekly performance CSV to update Employee Digital Twins.</p>
        </div>
      </div>

      <div className="dev-import-controls">
        <label className="dev-import-file-label">
          CSV File
          <input type="file" accept=".csv,text/csv" onChange={handleFileChange} disabled={submitting} />
        </label>
        <button
          type="button"
          className="primary-btn"
          onClick={handleUpload}
          disabled={!file || submitting}
        >
          {submitting ? "Uploading…" : "Upload and Update Digital Twins"}
        </button>
      </div>

      {fileError && <div className="result-box error">{fileError}</div>}

      {submitting && (
        <div className="sim-progress">
          <div className="sim-progress-row sim-progress-active">
            <span className="sim-progress-icon"><span className="sim-spinner" /></span>
            <span className="sim-progress-label">Importing weekly performance and updating Digital Twins…</span>
          </div>
        </div>
      )}

      {error && <div className="result-box error">{error}</div>}

      {rejected && (
        <div className="result-box error">
          Import rejected -- nothing was written.
          <ul className="dev-import-error-list">
            {(rejected.errors ?? []).map((msg, i) => (
              <li key={i}>{msg}</li>
            ))}
          </ul>
        </div>
      )}

      {result && (
        <div>
          <div className={`result-box ${panelClass}`}>
            {isSuccess && !hasWarning && "Import completed successfully."}
            {hasWarning && result.twins_updated === 0 && "Import completed, but no Digital Twins were updated -- see validation errors below."}
            {hasWarning && result.twins_updated > 0 && "Import completed with some rows rejected or skipped -- see details below."}
          </div>

          <div className="wf-stat-grid" style={{ marginBottom: 16 }}>
            <div className="wf-stat-tile" style={{ "--accent-color": "#6b7280" }}>
              <span className="wf-stat-value">{result.status}</span>
              <span className="wf-stat-label">Status</span>
            </div>
            <div className="wf-stat-tile" style={{ "--accent-color": "#2563eb" }}>
              <span className="wf-stat-value">{result.rows_received}</span>
              <span className="wf-stat-label">Rows Received</span>
            </div>
            <div className="wf-stat-tile" style={{ "--accent-color": "#059669" }}>
              <span className="wf-stat-value">{result.rows_processed}</span>
              <span className="wf-stat-label">Rows Processed</span>
            </div>
            <div className="wf-stat-tile" style={{ "--accent-color": "#dc2626" }}>
              <span className="wf-stat-value">{result.rows_rejected}</span>
              <span className="wf-stat-label">Rows Rejected</span>
            </div>
            <div className="wf-stat-tile" style={{ "--accent-color": "#d97706" }}>
              <span className="wf-stat-value">{result.duplicates_skipped}</span>
              <span className="wf-stat-label">Duplicates Skipped</span>
            </div>
            <div className="wf-stat-tile" style={{ "--accent-color": "#7c3aed" }}>
              <span className="wf-stat-value">{result.employees_affected}</span>
              <span className="wf-stat-label">Employees Affected</span>
            </div>
            <div className="wf-stat-tile" style={{ "--accent-color": "#f2761e" }}>
              <span className="wf-stat-value">{result.twins_updated}</span>
              <span className="wf-stat-label">Twins Updated</span>
            </div>
            <div className="wf-stat-tile" style={{ "--accent-color": "#0891b2" }}>
              <span className="wf-stat-value">{result.chemistry_pairs_updated}</span>
              <span className="wf-stat-label">Chemistry Pairs Updated</span>
            </div>
            <div className="wf-stat-tile" style={{ "--accent-color": "#64748b" }}>
              <span className="wf-stat-value" style={{ fontSize: 13 }}>{result.batch_id?.slice(0, 12)}…</span>
              <span className="wf-stat-label">Batch ID</span>
            </div>
          </div>

          {result.errors?.length > 0 && (
            <details className="dev-import-details" open={errorsOpen} onToggle={(e) => setErrorsOpen(e.target.open)}>
              <summary>View validation errors ({result.errors.length})</summary>
              <ul className="dev-import-error-list">
                {result.errors.map((e, i) => (
                  <li key={i}>
                    <strong>{errorLabel(e)}:</strong> {(e.errors ?? []).join(", ")}
                  </li>
                ))}
              </ul>
            </details>
          )}

          {result.twins_updated > 0 && (
            <div className="dev-import-verification">
              <div className="result-box success" style={{ marginTop: 16 }}>
                ✓ Digital Twin update completed successfully.
              </div>

              {result.twin_update_summary?.length > 0 && (
                <div className="emp-table-wrap" style={{ marginTop: 12 }}>
                  <table className="emp-table">
                    <thead>
                      <tr>
                        <th>Employee ID</th>
                        {TWIN_COLUMNS.map((c) => <th key={c.field}>{c.label}: before → after</th>)}
                        <th>Verify</th>
                      </tr>
                    </thead>
                    <tbody>
                      {result.twin_update_summary.map((entry) => {
                        const live = liveTwins[entry.employee_id];
                        return (
                          <tr key={entry.employee_id}>
                            <td>{entry.employee_id}</td>
                            {TWIN_COLUMNS.map((c) => {
                              const before = entry.before?.[c.field];
                              const after = entry.after?.[c.field];
                              const changed = before !== after;
                              const liveValue = live ? live[c.field] : null;
                              return (
                                <td key={c.field} className={changed ? "dev-import-changed" : ""}>
                                  {formatValue(c.field, before)} → {formatValue(c.field, after)}
                                  {live && (
                                    <span className="dev-import-live-confirm">
                                      {" "}(live: {formatValue(c.field, liveValue)})
                                    </span>
                                  )}
                                </td>
                              );
                            })}
                            <td>
                              <button
                                type="button"
                                className="secondary-btn dev-import-refresh-btn"
                                onClick={() => handleRefreshEmployee(entry.employee_id)}
                                disabled={refreshingId === entry.employee_id}
                              >
                                {refreshingId === entry.employee_id ? "…" : "↻ Refresh"}
                              </button>
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
