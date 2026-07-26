import { useState, useEffect } from "react";

export default function AutomationCenter({ onClose }) {
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    fetch("/automation/status")
      .then((r) => r.json())
      .then((d) => { setData(d); setLoading(false); })
      .catch(() => setLoading(false));
  }, []);

  const webhookUrl = data?.webhook_url ? `${window.location.origin}${data.webhook_url}` : null;

  return (
    <div className="modal-overlay" onClick={onClose}>
      <div className="modal-panel modal-panel-wide" onClick={(e) => e.stopPropagation()}>
        <div className="section-heading">
          <div>
            <span className="ask-eyebrow">Platform</span>
            <h2>Automation Center</h2>
            <p>Prepared for a future n8n integration — not connected yet.</p>
          </div>
          <button className="modal-close" onClick={onClose} title="Close" style={{ position: "static", flexShrink: 0 }}>✕</button>
        </div>

        {loading ? (
          <div className="emp-empty">Loading automation status…</div>
        ) : (
          <div>
            <div className="result-box info">
              No workflow automation platform is connected yet. This page is ready to display real workflow
              activity once n8n (or another automation tool) is wired up — nothing shown here is simulated.
            </div>

            <div className="wf-stat-grid" style={{ marginBottom: 20 }}>
              <div className="wf-stat-tile" style={{ "--accent-color": "#94a3b8" }}>
                <span className="wf-stat-value">{data?.workflows?.length ?? 0}</span>
                <span className="wf-stat-label">Configured Workflows</span>
              </div>
              <div className="wf-stat-tile" style={{ "--accent-color": "#94a3b8" }}>
                <span className="wf-stat-value">Never</span>
                <span className="wf-stat-label">Last Execution</span>
              </div>
              <div className="wf-stat-tile" style={{ "--accent-color": "#dc2626" }}>
                <span className="wf-stat-value">Not Connected</span>
                <span className="wf-stat-label">Automation Health</span>
              </div>
            </div>

            <div className="dash-panel dash-panel-full" style={{ marginBottom: 20 }}>
              <p className="dash-panel-title">Webhook Endpoint (real, ready to receive)</p>
              <p className="wizard-step-intro">
                Point a future n8n workflow at this URL. It is a real, live backend endpoint today — it
                acknowledges any request but takes no action until automation logic is implemented.
              </p>
              <code style={{ display: "block", padding: "10px 14px", background: "var(--soft)", borderRadius: 10, fontSize: 13 }}>
                POST {webhookUrl ?? data?.webhook_url}
              </code>
            </div>

            <p className="dash-panel-title">Execution History</p>
            <div className="dash-no-data">No executions yet.</div>
          </div>
        )}
      </div>
    </div>
  );
}
