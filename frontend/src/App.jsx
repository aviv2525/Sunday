import { useState } from "react";
import AskSection from "./components/AskSection";
import "./App.css";

const FILE_FIELDS = [
  { name: "branches",          label: "Branches" },
  { name: "employees",         label: "Employees" },
  { name: "products",          label: "Products" },
  { name: "branch_inventory",  label: "Branch Inventory" },
  { name: "shifts",            label: "Shifts" },
  { name: "shift_requests",    label: "Shift Requests" },
  { name: "sales",             label: "Sales" },
  { name: "daily_branch_cash", label: "Daily Branch Cash" },
];

const NAV_ITEMS = [
  { href: "#overview", label: "Overview",    icon: "◈" },
  { href: "#ask",      label: "Ask AI",      icon: "✦" },
  { href: "#aws",      label: "AWS Flow",    icon: "⬡" },
];

function SidebarUpload() {
  const [files, setFiles] = useState({});
  const [loading, setLoading] = useState(false);
  const [result, setResult] = useState(null);

  const handleFileChange = (e) => {
    setFiles((prev) => ({ ...prev, [e.target.name]: e.target.files[0] }));
    setResult(null);
  };

  const selectedCount = Object.values(files).filter(Boolean).length;

  const handleUpload = async () => {
    if (selectedCount === 0) return;
    setLoading(true);
    setResult(null);
    try {
      const formData = new FormData();
      Object.keys(files).forEach((key) => formData.append(key, files[key]));
      const res = await fetch("http://127.0.0.1:5000/upload", { method: "POST", body: formData });
      const data = await res.json();
      setResult({ ok: res.ok, message: data.message || JSON.stringify(data) });
    } catch {
      setResult({ ok: false, message: "Cannot reach server." });
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="sidebar-upload">
      {FILE_FIELDS.map(({ name, label }) => {
        const picked = files[name];
        return (
          <label key={name} className={`sidebar-file-row ${picked ? "picked" : ""}`}>
            <span className="sidebar-file-icon">{picked ? "✓" : "+"}</span>
            <span className="sidebar-file-label">{picked ? picked.name : label}</span>
            <input type="file" name={name} accept=".csv" onChange={handleFileChange} style={{ display: "none" }} />
          </label>
        );
      })}

      <button
        className="sidebar-upload-btn"
        onClick={handleUpload}
        disabled={loading || selectedCount === 0}
      >
        {loading ? "Uploading…" : `Upload${selectedCount > 0 ? ` (${selectedCount})` : ""}`}
      </button>

      {result && (
        <div className={`sidebar-upload-result ${result.ok ? "ok" : "err"}`}>
          {result.ok ? "✓ " : "✗ "}{result.message}
        </div>
      )}
    </div>
  );
}

const STAT_CARDS = [
  { label: "Branches",     value: "8",       sub: "Across multiple regions", accent: "#2563eb", icon: "◈" },
  { label: "Employees",    value: "82",      sub: "Assigned to branches",    accent: "#7c3aed", icon: "◉" },
  { label: "Data Sources", value: "8",       sub: "CSV files uploaded to S3",accent: "#0891b2", icon: "⊞" },
  { label: "AI Layer",     value: "Bedrock", sub: "Knowledge Base + boto3",  accent: "#059669", icon: "✦" },
];

const FLOW_STEPS = [
  { label: "CSV Files",   icon: "⊞", step: "01" },
  { label: "S3 Bucket",   icon: "☁", step: "02" },
  { label: "Bedrock KB",  icon: "✦", step: "03" },
  { label: "Flask API",   icon: "⚙", step: "04" },
  { label: "React UI",    icon: "◈", step: "05" },
];

function App() {
  const [uploadOpen, setUploadOpen] = useState(false);

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <div className="logo">
          <span className="logo-icon">SI</span>
          <div>
            <h2>SalesInsight AI</h2>
            <p>Retail Chain Intelligence</p>
          </div>
        </div>

        <nav>
          {NAV_ITEMS.map(({ href, label, icon }) => (
            <a key={href} href={href}>
              <span className="nav-icon">{icon}</span>
              {label}
            </a>
          ))}

          <a
            href="#upload"
            onClick={(e) => { e.preventDefault(); setUploadOpen((p) => !p); }}
            className={uploadOpen ? "nav-active" : ""}
          >
            <span className="nav-icon">↑</span>
            <span style={{ flex: 1 }}>Data Upload</span>
            <span className="nav-chevron">{uploadOpen ? "▲" : "▼"}</span>
          </a>

          {uploadOpen && <SidebarUpload />}
        </nav>

        <div className="sidebar-footer">
          <span className="status-dot"></span>
          Flask API Connected
        </div>
      </aside>

      <main className="main-content">
        <section className="hero" id="overview">
          <div>
            <span className="badge">Multi-Branch Retail Analytics</span>
            <h1>SalesInsight AI</h1>
            <p>AI-powered decision support for retail chains, branch managers, and business owners.</p>
          </div>

          <div className="hero-card">
            <p>Current Mode</p>
            <h3>Demo Environment</h3>
            <div className="hero-stack">
              {["React", "Flask", "AWS S3", "Bedrock"].map((item) => (
                <span key={item} className="hero-stack-pill">{item}</span>
              ))}
            </div>
          </div>
        </section>

        <section className="stats-grid">
          {STAT_CARDS.map(({ label, value, sub, accent, icon }) => (
            <div key={label} className="stat-card" style={{ "--accent-color": accent }}>
              <div className="stat-icon" style={{ background: `${accent}18`, color: accent }}>{icon}</div>
              <p>{label}</p>
              <h3>{value}</h3>
              <span>{sub}</span>
            </div>
          ))}
        </section>

        <section id="ask">
          <AskSection />
        </section>

        <section className="card aws-flow" id="aws">
          <h2>AWS Project Flow</h2>
          <div className="flow-grid">
            {FLOW_STEPS.map(({ label, icon, step }, i) => (
              <>
                <div key={label} className="flow-step">
                  <span className="flow-step-num">{step}</span>
                  <span className="flow-step-icon">{icon}</span>
                  <span className="flow-step-label">{label}</span>
                </div>
                {i < FLOW_STEPS.length - 1 && <span key={`arrow-${i}`} className="flow-arrow">→</span>}
              </>
            ))}
          </div>
        </section>
      </main>
    </div>
  );
}

export default App;
