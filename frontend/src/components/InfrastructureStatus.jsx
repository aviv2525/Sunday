import { useState, useEffect } from "react";

function statusClass(status) {
  const s = status.toLowerCase();
  if (s.includes("operational") || s.includes("configured") || s.includes("shadow")) return "status-active";
  if (s.includes("not connected") || s.includes("disconnected") || s.includes("not trained") || s.includes("not configured")) return "status-inactive";
  return "";
}

function timeAgo(isoString) {
  if (!isoString) return "Never";
  const then = new Date(isoString).getTime();
  const diffMinutes = Math.round((Date.now() - then) / 60000);
  if (diffMinutes < 1) return "just now";
  if (diffMinutes < 60) return `${diffMinutes}m ago`;
  const diffHours = Math.round(diffMinutes / 60);
  if (diffHours < 24) return `${diffHours}h ago`;
  return `${Math.round(diffHours / 24)}d ago`;
}

export default function InfrastructureStatus({ onClose }) {
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);

  useEffect(() => {
    fetch("/platform/infrastructure-status")
      .then((r) => r.json())
      .then((d) => { setData(d); setLoading(false); })
      .catch((err) => { setError(err.message); setLoading(false); });
  }, []);

  return (
    <div className="modal-overlay" onClick={onClose}>
      <div className="modal-panel modal-panel-wide" onClick={(e) => e.stopPropagation()}>
        <div className="section-heading">
          <div>
            <span className="ask-eyebrow">Platform</span>
            <h2>Infrastructure Status</h2>
            <p>Real status for every Sunday subsystem — no simulated health indicators.</p>
          </div>
          <button className="modal-close" onClick={onClose} title="Close" style={{ position: "static", flexShrink: 0 }}>✕</button>
        </div>

        {loading ? (
          <div className="emp-empty">Checking subsystems…</div>
        ) : error || !data ? (
          <div className="result-box error">Could not load infrastructure status{error ? `: ${error}` : "."}</div>
        ) : (
          <div className="emp-table-wrap">
            <table className="emp-table">
              <thead>
                <tr><th>Service</th><th>Status</th><th>Connection State</th><th>Last Activity</th><th>Detail</th></tr>
              </thead>
              <tbody>
                {data.services.map((s) => (
                  <tr key={s.service}>
                    <td><strong>{s.service}</strong></td>
                    <td><span className={`status-badge ${statusClass(s.status)}`}>{s.status}</span></td>
                    <td>{s.connection_state}</td>
                    <td>{timeAgo(s.last_activity)}</td>
                    <td style={{ color: "var(--muted)", fontSize: 12 }}>{s.detail || "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}
