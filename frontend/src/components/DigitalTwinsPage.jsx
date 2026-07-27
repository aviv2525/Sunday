import { useEffect, useMemo, useState } from "react";
import EmployeeCard from "./EmployeeCard";

export default function DigitalTwinsPage() {
  const [employees, setEmployees] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [search, setSearch] = useState("");
  const [branchFilter, setBranchFilter] = useState("all");
  const [selected, setSelected] = useState(null);
  const [lastUpdated, setLastUpdated] = useState(null);

  useEffect(() => {
    fetch("/employees")
      .then((r) => r.json())
      .then((data) => {
        if (data.error) throw new Error(data.error);
        setEmployees(data.employees ?? []);
        setLastUpdated(new Date());
      })
      .catch((err) => setError(err.message))
      .finally(() => setLoading(false));
  }, []);

  const branches = useMemo(
    () => Array.from(new Set(employees.map((e) => e.branch_city).filter(Boolean))).sort(),
    [employees],
  );

  const filtered = employees.filter((e) => {
    if (branchFilter !== "all" && e.branch_city !== branchFilter) return false;
    if (search && !e.full_name?.toLowerCase().includes(search.toLowerCase())) return false;
    return true;
  });

  const lowConfidenceCount = employees.filter((e) => e.profile_confidence != null && e.profile_confidence < 0.5).length;

  return (
    <div className="page-shell">
      <div className="page-header">
        <div>
          <h1>Digital Twins</h1>
          <p>Live, evidence-weighted employee profiles -- read straight from DynamoDB, updated incrementally after every completed week.</p>
        </div>
        <div className="page-header-stats-wrap">
          {lastUpdated && (
            <span className="page-header-updated">Last update: {lastUpdated.toLocaleTimeString()}</span>
          )}
          <div className="page-header-stats">
            <div className="page-header-stat">
              <span className="page-header-stat-value">{employees.length}</span>
              <span className="page-header-stat-label">Active twins</span>
            </div>
            <div className="page-header-stat">
              <span className="page-header-stat-value tone-low-text">{lowConfidenceCount}</span>
              <span className="page-header-stat-label">Low confidence</span>
            </div>
          </div>
        </div>
      </div>

      <div className="page-toolbar">
        <input
          className="page-search"
          placeholder="Search by name…"
          value={search}
          onChange={(e) => setSearch(e.target.value)}
        />
        <select value={branchFilter} onChange={(e) => setBranchFilter(e.target.value)}>
          <option value="all">All branches</option>
          {branches.map((b) => <option key={b} value={b}>{b}</option>)}
        </select>
      </div>

      {loading && <div className="dash-no-data">Loading Digital Twins…</div>}
      {error && <div className="result-box error">{error}</div>}

      {!loading && !error && (
        <div className="employee-card-grid">
          {filtered.map((employee) => (
            <EmployeeCard
              key={employee.employee_id}
              employee={employee}
              selected={selected?.employee_id === employee.employee_id}
              onClick={(e) => setSelected((prev) => (prev?.employee_id === e.employee_id ? null : e))}
            />
          ))}
          {filtered.length === 0 && <div className="dash-no-data">No employees match this filter.</div>}
        </div>
      )}

      {selected && (
        <div className="detail-flyout">
          <div className="detail-flyout-header">
            <h3>{selected.full_name}</h3>
            <button className="modal-close" style={{ position: "static" }} onClick={() => setSelected(null)}>✕</button>
          </div>
          <div className="detail-flyout-grid">
            <div><span>Overall Twin Score</span><strong>{selected.overall_twin_score ?? "—"}</strong></div>
            <div><span>Sales Readiness</span><strong>{selected.sales_readiness_score ?? "—"}</strong></div>
            <div><span>Customer Service</span><strong>{selected.customer_service_score ?? "—"}</strong></div>
            <div><span>Reliability</span><strong>{selected.reliability_score ?? "—"}</strong></div>
            <div><span>Teamwork</span><strong>{selected.teamwork_score ?? "—"}</strong></div>
            <div><span>Initiative</span><strong>{selected.initiative_score ?? "—"}</strong></div>
            <div><span>Preferred Shift</span><strong>{selected.preferred_shift ?? "—"}</strong></div>
            <div><span>Profile Confidence</span><strong>{selected.profile_confidence != null ? `${Math.round(selected.profile_confidence * 100)}%` : "—"}</strong></div>
          </div>
        </div>
      )}
    </div>
  );
}
