import { useState, useRef, useEffect } from "react";
import AskSection from "./components/AskSection";
import EmployeeSection from "./components/EmployeeSection";
import "./App.css";

const KNOWN_FIELDS = [
  "branches", "employees", "products", "branch_inventory",
  "shifts", "shift_requests", "sales", "daily_branch_cash",
];

function guessField(filename) {
  const base = filename.toLowerCase().replace(/\.csv$/i, "").replace(/[\s-]/g, "_");
  return KNOWN_FIELDS.find((f) => base.includes(f)) ?? base;
}

const NAV_ITEMS = [
  { href: "#overview",  label: "Overview",  icon: "◈" },
  { href: "#ask",       label: "Ask AI",    icon: "✦" },
  { href: "#employees", label: "Employees", icon: "◉" },
  { href: "#aws",       label: "AWS Flow",  icon: "⬡" },
];

function SidebarUpload() {
  const [uploading, setUploading] = useState(false);
  const [uploaded, setUploaded] = useState([]);
  const [notice, setNotice] = useState(null);
  const inputRef = useRef(null);

  const handleFiles = async (fileList) => {
    const csvs = Array.from(fileList).filter((f) => f.name.endsWith(".csv"));
    if (csvs.length === 0) return;
    setUploading(true);
    setNotice(null);
    try {
      const formData = new FormData();
      csvs.forEach((f) => formData.append(guessField(f.name), f));
      const res = await fetch("/upload", { method: "POST", body: formData });
      const data = await res.json();
      if (res.ok) {
        const newCats = data.uploaded ?? [];
        setUploaded((prev) => [...new Set([...prev, ...newCats])]);
        setNotice({ ok: true, message: `${newCats.length} file(s) uploaded` });
      } else {
        setNotice({ ok: false, message: data.error || "Upload failed." });
      }
    } catch {
      setNotice({ ok: false, message: "Cannot reach server." });
    } finally {
      setUploading(false);
    }
  };

  return (
    <div className="sidebar-upload">
      <input
        ref={inputRef}
        type="file"
        accept=".csv"
        multiple
        style={{ display: "none" }}
        onChange={(e) => { handleFiles(e.target.files); e.target.value = ""; }}
      />
      <button
        className="sidebar-upload-btn"
        onClick={() => inputRef.current?.click()}
        disabled={uploading}
      >
        {uploading ? "Uploading…" : "↑  Upload CSV files"}
      </button>

      {notice && (
        <div className={`sidebar-upload-result ${notice.ok ? "ok" : "err"}`}>
          {notice.ok ? "✓ " : "✗ "}{notice.message}
        </div>
      )}

      {uploaded.length > 0 && (
        <div className="sidebar-uploaded-list">
          {uploaded.map((cat) => (
            <span key={cat} className="sidebar-uploaded-pill">
              ✓ {cat.replace(/_/g, " ")}
            </span>
          ))}
        </div>
      )}
    </div>
  );
}

function SystemStatus() {
  const [api, setApi] = useState("checking");
  const [fileCount, setFileCount] = useState(null);

  useEffect(() => {
    fetch("/uploads/status")
      .then((r) => r.json())
      .then((d) => { setApi("connected"); setFileCount(d.count ?? 0); })
      .catch(() => setApi("offline"));
  }, []);

  const rows = [
    {
      label: "Flask API",
      value: api === "connected" ? "Connected" : api === "checking" ? "Checking…" : "Offline",
      color: api === "connected" ? "green" : api === "checking" ? "yellow" : "red",
    },
    {
      label: "S3 Files",
      value: fileCount === null ? "…" : `${fileCount} / 8`,
      color: "blue",
    },
    {
      label: "Bedrock Agent",
      value: "Ready",
      color: "purple",
    },
  ];

  return (
    <div className="hero-card">
      <p>System Status</p>
      <div className="hero-status-rows">
        {rows.map(({ label, value, color }) => (
          <div key={label} className="hero-status-row">
            <span className={`hero-status-dot hero-status-dot-${color}`} />
            <span className="hero-status-label">{label}</span>
            <span className="hero-status-value">{value}</span>
          </div>
        ))}
      </div>
    </div>
  );
}

const STAT_CARDS = [
  { label: "Branches",     value: "8",       sub: "Across multiple regions",  accent: "#2563eb", icon: "◈" },
  { label: "Employees",    value: "82",      sub: "Assigned to branches",     accent: "#7c3aed", icon: "◉" },
  { label: "Data Sources", value: "8",       sub: "CSV files uploaded to S3", accent: "#0891b2", icon: "⊞" },
  { label: "AI Layer",     value: "Bedrock", sub: "Agent + Knowledge Base",  accent: "#059669", icon: "✦" },
];

const FLOW_STEPS = [
  { label: "CSV Files",      icon: "⊞", step: "01" },
  { label: "S3 Bucket",      icon: "☁", step: "02" },
  { label: "Bedrock Agent",  icon: "✦", step: "03" },
  { label: "Flask API",      icon: "⚙", step: "04" },
  { label: "React UI",       icon: "◈", step: "05" },
];

function App() {
  const [employeeOpen, setEmployeeOpen] = useState(false);
  const [darkMode, setDarkMode] = useState(
    () => localStorage.getItem("darkMode") === "true"
  );

  useEffect(() => {
    document.documentElement.classList.toggle("dark", darkMode);
    localStorage.setItem("darkMode", darkMode);
  }, [darkMode]);

  return (
    <div className="app-shell">
      {employeeOpen && <EmployeeSection onClose={() => setEmployeeOpen(false)} />}

      <aside className="sidebar">
        <div className="logo">
          <span className="logo-icon">SI</span>
          <div>
            <h2>SalesInsight AI</h2>
            <p>Retail Chain Intelligence</p>
          </div>
        </div>

        <nav>
          {NAV_ITEMS.map(({ href, label, icon }) =>
            label === "Employees" ? (
              <a key={href} href="#" onClick={(e) => { e.preventDefault(); setEmployeeOpen(true); }}>
                <span className="nav-icon">{icon}</span>
                {label}
              </a>
            ) : (
              <a key={href} href={href}>
                <span className="nav-icon">{icon}</span>
                {label}
              </a>
            )
          )}

          <div className="nav-divider" />
          <span className="nav-section-label">Data Upload</span>
          <SidebarUpload />
        </nav>

        <div className="sidebar-footer">
          <span className="status-dot"></span>
          <span style={{ flex: 1 }}>Flask API Connected</span>
          <button
            className="dark-toggle"
            onClick={() => setDarkMode((d) => !d)}
            title={darkMode ? "Switch to light mode" : "Switch to dark mode"}
          >
            {darkMode ? "◑" : "◐"}
          </button>
        </div>
      </aside>

      <main className="main-content">
        <section className="hero" id="overview">
          <div>
            <span className="badge">Multi-Branch Retail Analytics</span>
            <h1>SalesInsight AI</h1>
            <p>AI-powered decision support for retail chains, branch managers, and business owners.</p>
          </div>

          <SystemStatus />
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
