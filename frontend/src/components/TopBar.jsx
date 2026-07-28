import { useEffect, useRef, useState } from "react";

/**
 * Persistent status bar: live model/connectivity indicator for the AI
 * Assistant. (Branch/week context selectors were removed -- the AI
 * Assistant resolves branch/employee/week context from the question text
 * itself via its tools, so a global pinned selector wasn't adding value.)
 */
export default function TopBar({ agentStatus }) {
  const [modelMenuOpen, setModelMenuOpen] = useState(false);
  const modelFieldRef = useRef(null);

  useEffect(() => {
    if (!modelMenuOpen) return;
    const handleClickOutside = (e) => {
      if (modelFieldRef.current && !modelFieldRef.current.contains(e.target)) {
        setModelMenuOpen(false);
      }
    };
    document.addEventListener("mousedown", handleClickOutside);
    return () => document.removeEventListener("mousedown", handleClickOutside);
  }, [modelMenuOpen]);

  return (
    <div className="topbar">
      <div className="topbar-spacer" />

      <div className="topbar-status-pill">
        <span className="topbar-status-pill-top">
          <span className="status-dot" style={{ margin: 0 }} />
          {agentStatus?.ok ? "Data Synced" : "Checking…"}
        </span>
        <span className="topbar-status-pill-sub">Live from DynamoDB</span>
      </div>

      <div className="topbar-field topbar-model-field" ref={modelFieldRef}>
        <label>Model</label>
        <div className="topbar-model-row">
          <span className="topbar-control">
            {agentStatus?.ok ? `☁ ${agentStatus.model}` : "—"}
          </span>
          <button
            type="button"
            className="topbar-model-arrow"
            onClick={() => setModelMenuOpen((o) => !o)}
            title="Model options"
          >
            ▾
          </button>
          {modelMenuOpen && (
            <div className="topbar-model-menu">
              <button type="button" className="topbar-model-menu-item" onClick={() => setModelMenuOpen(false)}>
                + Add Model
              </button>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
