import { useState, useEffect } from "react";
import TopBar from "./components/TopBar";
import AgentChat from "./components/AgentChat";
import DigitalTwinsPage from "./components/DigitalTwinsPage";
import ChemistryPage from "./components/ChemistryPage";
import WeeklyPlanningPage from "./components/WeeklyPlanningPage";
import OverviewDashboard from "./components/OverviewDashboard";
import EmployeeSection from "./components/EmployeeSection";
import ShiftSimulationModal from "./components/ShiftSimulationModal";
import CloudSync from "./components/CloudSync";
import AutomationCenter from "./components/AutomationCenter";
import InfrastructureStatus from "./components/InfrastructureStatus";
import "./App.css";

function SunLogoIcon() {
  return (
    <svg width="22" height="22" viewBox="0 0 44 44" fill="none" aria-hidden="true">
      <circle cx="22" cy="22" r="9" fill="white" />
      <g stroke="white" strokeWidth="3" strokeLinecap="round">
        <line x1="22" y1="4" x2="22" y2="9" />
        <line x1="22" y1="35" x2="22" y2="40" />
        <line x1="4" y1="22" x2="9" y2="22" />
        <line x1="35" y1="22" x2="40" y2="22" />
        <line x1="9.4" y1="9.4" x2="12.8" y2="12.8" />
        <line x1="31.2" y1="31.2" x2="34.6" y2="34.6" />
        <line x1="9.4" y1="34.6" x2="12.8" y2="31.2" />
        <line x1="31.2" y1="12.8" x2="34.6" y2="9.4" />
      </g>
    </svg>
  );
}

const KNOWN_FIELDS = [
  "branches", "employees", "products", "branch_inventory",
  "shifts", "shift_requests", "sales", "daily_branch_cash",
];

function guessField(filename) {
  const base = filename.toLowerCase().replace(/\.csv$/i, "").replace(/[\s-]/g, "_");
  return KNOWN_FIELDS.find((f) => base.includes(f)) ?? base;
}

// Matches the approved reference design's flat nav order. Cloud Sync and
// Automation aren't in the reference mockup but stay reachable here --
// dropping them would be a real functionality regression, not a redesign.
//
// "Schedule Alternatives" was previously a second nav entry pointing at a
// near-duplicate screen of "Weekly Planning" (both ultimately showed the
// same comparison cards) -- per explicit UX feedback ("never multiple
// buttons/routes leading to the same screen"), Weekly Planning is now the
// single entry point: generate -> compare -> select -> run simulation.
const NAV_ITEMS = [
  { key: "assistant", label: "AI Assistant", icon: "✦" },
  { key: "workforce", label: "Workforce Overview", icon: "◉" },
  { key: "digitalTwins", label: "Digital Twins", icon: "❖" },
  { key: "employees", label: "Employees", icon: "◐" },
  { key: "chemistry", label: "Employee Chemistry", icon: "◈" },
  { key: "planning", label: "Weekly Planning", icon: "▤" },
  { key: "simulations", label: "Simulations", icon: "⟳" },
  { key: "infrastructure", label: "System Monitoring", icon: "▣" },
  { key: "cloudSync", label: "Cloud Sync", icon: "☁" },
  { key: "automation", label: "Automation", icon: "⚙" },
];

const PAGE_KEYS = new Set(["assistant", "digitalTwins", "chemistry", "planning", "workforce"]);

function SidebarUpload({ onUploaded }) {
  const [uploading, setUploading] = useState(false);
  const [uploaded, setUploaded] = useState([]);
  const [notice, setNotice] = useState(null);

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
        onUploaded?.();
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
        type="file"
        accept=".csv"
        multiple
        style={{ display: "none" }}
        id="sidebar-upload-input"
        onChange={(e) => { handleFiles(e.target.files); e.target.value = ""; }}
      />
      <button
        className="sidebar-upload-btn"
        onClick={() => document.getElementById("sidebar-upload-input")?.click()}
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

export default function App() {
  const [activePage, setActivePage] = useState("assistant");
  const [employeeOpen, setEmployeeOpen] = useState(false);
  const [cloudSyncOpen, setCloudSyncOpen] = useState(false);
  const [automationOpen, setAutomationOpen] = useState(false);
  const [infrastructureOpen, setInfrastructureOpen] = useState(false);
  const [simulationOpen, setSimulationOpen] = useState(false);
  const [simulationTarget, setSimulationTarget] = useState(null); // {schedule_id, scheduling_cycle_id, branch_city, week_start} or null
  const [darkMode, setDarkMode] = useState(
    () => localStorage.getItem("darkMode") === "true"
  );

  const [agentStatus, setAgentStatus] = useState(null);

  useEffect(() => {
    document.documentElement.classList.toggle("dark", darkMode);
    localStorage.setItem("darkMode", darkMode);
  }, [darkMode]);

  useEffect(() => {
    fetch("/ai-agent/status").then((r) => r.json()).then(setAgentStatus).catch(() => setAgentStatus({ ok: false }));
  }, []);

  const openByKey = {
    assistant: () => setActivePage("assistant"),
    digitalTwins: () => setActivePage("digitalTwins"),
    chemistry: () => setActivePage("chemistry"),
    planning: () => setActivePage("planning"),
    workforce: () => setActivePage("workforce"),
    simulations: () => { setSimulationTarget(null); setSimulationOpen(true); },
    employees: () => setEmployeeOpen(true),
    cloudSync: () => setCloudSyncOpen(true),
    automation: () => setAutomationOpen(true),
    infrastructure: () => setInfrastructureOpen(true),
  };

  return (
    <div className="app-shell">
      {employeeOpen && <EmployeeSection onClose={() => setEmployeeOpen(false)} onEmployeeAdded={() => {}} />}
      {cloudSyncOpen && <CloudSync onClose={() => setCloudSyncOpen(false)} />}
      {automationOpen && <AutomationCenter onClose={() => setAutomationOpen(false)} />}
      {infrastructureOpen && <InfrastructureStatus onClose={() => setInfrastructureOpen(false)} />}
      {simulationOpen && (
        <ShiftSimulationModal
          selectedScheduleId={simulationTarget?.schedule_id ?? null}
          latestCycle={simulationTarget ?? null}
          onClose={() => setSimulationOpen(false)}
        />
      )}

      <aside className="sidebar">
        <div className="logo">
          <span className="logo-icon"><SunLogoIcon /></span>
          <div>
            <h2>sunday</h2>
            <p>AI Workforce Planning</p>
          </div>
        </div>

        <nav>
          {NAV_ITEMS.map(({ key, label, icon }) => (
            <a
              key={key}
              href="#"
              className={activePage === key && PAGE_KEYS.has(key) ? "nav-active" : ""}
              onClick={(e) => { e.preventDefault(); openByKey[key](); }}
            >
              <span className="nav-icon">{icon}</span>
              {label}
            </a>
          ))}

          <div className="nav-divider" />
          <span className="nav-section-label">Data Upload</span>
          <SidebarUpload onUploaded={() => {}} />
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
        <TopBar agentStatus={agentStatus} />

        <div className="main-content-body">
          {activePage === "assistant" && (
            <AgentChat onNavigate={(key) => setActivePage(key)} />
          )}
          {activePage === "digitalTwins" && <DigitalTwinsPage />}
          {activePage === "chemistry" && <ChemistryPage />}
          {activePage === "planning" && (
            <WeeklyPlanningPage onRunSimulation={(schedule) => { setSimulationTarget(schedule); setSimulationOpen(true); }} />
          )}
          {activePage === "workforce" && (
            <div className="page-shell">
              <OverviewDashboard
                onOpenWeeklySchedules={() => setActivePage("planning")}
                onOpenSimulation={() => setSimulationOpen(true)}
                onOpenDigitalTwinCenter={() => setActivePage("digitalTwins")}
                onOpenEmployees={() => setEmployeeOpen(true)}
              />
            </div>
          )}
        </div>
      </main>
    </div>
  );
}
