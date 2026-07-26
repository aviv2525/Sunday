import { useEffect, useMemo, useState } from "react";

function scoreTone(score) {
  if (score == null) return "neutral";
  if (score >= 30) return "good";
  if (score >= 0) return "ok";
  return "low";
}

function ChemistryCard({ record }) {
  return (
    <div className="chemistry-card">
      <div className="chemistry-card-header">
        <span className="chemistry-pair">#{record.employee_a} ↔ #{record.employee_b}</span>
        <span className={`chemistry-score-pill tone-${scoreTone(record.chemistry_score)}`}>
          {record.chemistry_score}
        </span>
      </div>
      <div className="chemistry-card-context">{record.branch_city} · {record.weekday}</div>
      <div className="chemistry-card-stats">
        <div><span>Shifts together</span><strong>{record.shifts_together}</strong></div>
        <div><span>Total sales</span><strong>₪{Number(record.total_sales_ils ?? 0).toLocaleString()}</strong></div>
        <div><span>Cash issues</span><strong>{record.cash_issues}</strong></div>
      </div>
    </div>
  );
}

/**
 * Employee Chemistry -- read straight from the DynamoDB runtime entity
 * (bootstrapped once from historical data, updated incrementally per
 * completed week; never recomputed from CSV live).
 */
export default function ChemistryPage() {
  const [records, setRecords] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [branchFilter, setBranchFilter] = useState("all");
  const [search, setSearch] = useState("");

  useEffect(() => {
    fetch("/employee-chemistry")
      .then((r) => r.json())
      .then((data) => {
        if (data.error) throw new Error(data.error);
        setRecords(data.chemistry ?? []);
      })
      .catch((err) => setError(err.message))
      .finally(() => setLoading(false));
  }, []);

  const branches = useMemo(
    () => Array.from(new Set(records.map((r) => r.branch_city).filter(Boolean))).sort(),
    [records],
  );

  const filtered = records
    .filter((r) => branchFilter === "all" || r.branch_city === branchFilter)
    .filter((r) => !search || `${r.employee_a}`.includes(search) || `${r.employee_b}`.includes(search))
    .sort((a, b) => (b.chemistry_score ?? 0) - (a.chemistry_score ?? 0));

  return (
    <div className="page-shell">
      <div className="page-header">
        <div>
          <h1>Employee Chemistry</h1>
          <p>Evidence-based coworker relationships -- one record per pair, branch, and weekday. Read live from DynamoDB, never recomputed from historical CSV on demand.</p>
        </div>
        <div className="page-header-stats">
          <div className="page-header-stat">
            <span className="page-header-stat-value">{records.length}</span>
            <span className="page-header-stat-label">Pair-context records</span>
          </div>
        </div>
      </div>

      <div className="page-toolbar">
        <input
          className="page-search"
          placeholder="Filter by employee id…"
          value={search}
          onChange={(e) => setSearch(e.target.value)}
        />
        <select value={branchFilter} onChange={(e) => setBranchFilter(e.target.value)}>
          <option value="all">All branches</option>
          {branches.map((b) => <option key={b} value={b}>{b}</option>)}
        </select>
      </div>

      {loading && <div className="dash-no-data">Loading Employee Chemistry…</div>}
      {error && <div className="result-box error">{error}</div>}

      {!loading && !error && (
        <div className="chemistry-grid">
          {filtered.slice(0, 60).map((record) => (
            <ChemistryCard key={`${record.pair_key}-${record.context_key}`} record={record} />
          ))}
          {filtered.length === 0 && <div className="dash-no-data">No chemistry records match this filter.</div>}
        </div>
      )}
    </div>
  );
}
