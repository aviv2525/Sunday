import { useState, useEffect } from "react";

function formatBytes(bytes) {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

function syncStatusLabel(status) {
  return {
    in_sync: "In Sync", stale_local_copy: "Stale Local Copy", not_downloaded_locally: "Not Downloaded Locally",
  }[status] ?? status;
}

function syncStatusClass(status) {
  if (status === "in_sync") return "status-active";
  if (status === "stale_local_copy") return "status-on-leave";
  return "status-inactive";
}

export default function CloudSync({ onClose }) {
  const [bucketInfo, setBucketInfo] = useState(null);
  const [files, setFiles] = useState([]);
  const [history, setHistory] = useState([]);
  const [historyNote, setHistoryNote] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);

  // No synchronous setState here -- loading/error start via initial state
  // (or are explicitly reset by the Refresh button's own click handler,
  // a real event handler, not an effect), so every setState below happens
  // only inside a fetch callback.
  const fetchAll = () => {
    Promise.all([
      fetch("/cloud-sync/bucket-info").then((r) => r.json()),
      fetch("/cloud-sync/files").then((r) => r.json()),
      fetch("/cloud-sync/history").then((r) => r.json()),
    ])
      .then(([bucket, filesRes, historyRes]) => {
        setBucketInfo(bucket);
        if (filesRes.error) setError(filesRes.error);
        else setFiles(filesRes.files ?? []);
        if (!historyRes.error) {
          setHistory(historyRes.history ?? []);
          setHistoryNote(historyRes.note);
        }
        setLoading(false);
      })
      .catch((err) => { setError(err.message); setLoading(false); });
  };

  useEffect(() => { fetchAll(); }, []);

  const handleRefresh = () => {
    setLoading(true);
    setError(null);
    fetchAll();
  };

  return (
    <div className="modal-overlay" onClick={onClose}>
      <div className="modal-panel modal-panel-wide" onClick={(e) => e.stopPropagation()}>
        <div className="section-heading">
          <div>
            <span className="ask-eyebrow">Platform</span>
            <h2>Cloud Sync</h2>
            <p>Real Amazon S3 synchronization status for Sunday's source data.</p>
          </div>
          <button className="modal-close" onClick={onClose} title="Close" style={{ position: "static", flexShrink: 0 }}>✕</button>
        </div>

        {loading ? (
          <div className="emp-empty">Loading cloud sync status…</div>
        ) : (
          <div>
            {bucketInfo && (
              <div className="result-box info" style={{ marginBottom: 16 }}>
                Bucket <strong>{bucketInfo.bucket_name}</strong> · region {bucketInfo.region} · prefix <code>{bucketInfo.prefix}</code>
              </div>
            )}

            {error && <div className="result-box error">{error}</div>}

            <div className="dash-header" style={{ marginBottom: 8 }}>
              <p className="dash-panel-title" style={{ margin: 0 }}>Synced Files</p>
              <button className="secondary-btn" onClick={handleRefresh}>↻ Refresh</button>
            </div>

            {files.length === 0 && !error ? (
              <div className="dash-no-data">No files found under this bucket's tracked prefix.</div>
            ) : (
              <div className="emp-table-wrap" style={{ marginBottom: 20 }}>
                <table className="emp-table">
                  <thead>
                    <tr><th>File</th><th>Size</th><th>S3 Last Modified</th><th>Local Last Modified</th><th>Sync Status</th></tr>
                  </thead>
                  <tbody>
                    {files.map((f) => (
                      <tr key={f.filename}>
                        <td>{f.filename}</td>
                        <td>{formatBytes(f.size_bytes)}</td>
                        <td>{new Date(f.s3_last_modified).toLocaleString()}</td>
                        <td>{f.local_last_modified ? new Date(f.local_last_modified).toLocaleString() : "—"}</td>
                        <td><span className={`status-badge ${syncStatusClass(f.sync_status)}`}>{syncStatusLabel(f.sync_status)}</span></td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}

            <p className="dash-panel-title">Synchronization History</p>
            {historyNote && <p className="wizard-step-intro">{historyNote}</p>}
            {history.length === 0 ? (
              <div className="dash-no-data">No synchronization history available.</div>
            ) : (
              <div className="wf-import-list">
                {history.map((h, i) => (
                  <div key={i} className="wf-import-row" style={{ gridTemplateColumns: "1fr auto" }}>
                    <span>{h.filename}</span>
                    <span className="wf-import-date">{new Date(h.timestamp).toLocaleString()}</span>
                  </div>
                ))}
              </div>
            )}

            <div className="wizard-actions" style={{ justifyContent: "flex-end" }}>
              <p className="wizard-step-intro" style={{ margin: 0, flex: 1, textAlign: "left" }}>
                To upload new source files, use the "Upload CSV files" action in the sidebar — it writes directly to this bucket.
              </p>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
