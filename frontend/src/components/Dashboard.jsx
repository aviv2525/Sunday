import { useState, useEffect } from "react";
import WorkforceIntelligence from "./WorkforceIntelligence";
import DigitalWorkforceHealth from "./DigitalWorkforceHealth";
import DecisionCenter from "./DecisionCenter";

function polarToCartesian(cx, cy, r, deg) {
  const rad = (deg - 90) * Math.PI / 180;
  return { x: cx + r * Math.cos(rad), y: cy + r * Math.sin(rad) };
}

function donutPath(cx, cy, outerR, innerR, startDeg, endDeg) {
  if (endDeg - startDeg >= 360) endDeg = startDeg + 359.99;
  const p1 = polarToCartesian(cx, cy, outerR, startDeg);
  const p2 = polarToCartesian(cx, cy, outerR, endDeg);
  const p3 = polarToCartesian(cx, cy, innerR, endDeg);
  const p4 = polarToCartesian(cx, cy, innerR, startDeg);
  const large = endDeg - startDeg > 180 ? 1 : 0;
  return `M ${p1.x} ${p1.y} A ${outerR} ${outerR} 0 ${large} 1 ${p2.x} ${p2.y} L ${p3.x} ${p3.y} A ${innerR} ${innerR} 0 ${large} 0 ${p4.x} ${p4.y} Z`;
}

const STATUS_COLORS = {
  active:     "#22c55e",
  inactive:   "#ef4444",
  "on leave": "#f59e0b",
  "on-leave": "#f59e0b",
};

const BRANCH_COLORS = ["#2563eb", "#7c3aed", "#0891b2", "#059669", "#dc2626", "#d97706", "#db2777", "#0284c7"];
const PRODUCT_COLORS = ["#2563eb", "#7c3aed", "#0891b2", "#059669", "#d97706"];

function fmt(n) {
  if (n >= 1_000_000) return `₪${(n / 1_000_000).toFixed(1)}M`;
  if (n >= 1_000)     return `₪${(n / 1_000).toFixed(1)}K`;
  return `₪${Math.round(n)}`;
}

// ── Part A: Business Performance (existing analytics, unchanged) ──
function BusinessPerformance({ data, loading, error }) {
  const statusEntries = (data?.employee_status ?? []).map(({ status, count }) => ({
    label: status, count, color: STATUS_COLORS[status] ?? "#94a3b8",
  }));
  const total = data?.employee_total ?? 0;
  const CX = 72, CY = 72, OR = 60, IR = 38;
  let angle = 0;
  const segments = statusEntries.map(({ label, count, color }) => {
    const deg = total > 0 ? (count / total) * 360 : 0;
    const seg = { label, count, color, path: donutPath(CX, CY, OR, IR, angle, angle + deg - 1.5) };
    angle += deg;
    return seg;
  });

  const topSales   = data?.business_performance?.top_by_sales   ?? [];
  const topProfit  = data?.business_performance?.top_by_profit  ?? [];
  const maxSales   = topSales[0]?.total_sales  ?? 1;
  const maxProfit  = topProfit[0]?.total_profit ?? 1;

  const branches  = data?.business_performance?.branch_revenue ?? [];
  const maxRev    = branches[0]?.monthly_revenue_ils ?? 1;

  return (
    <div className="card dashboard-card" id="dashboard">
      <div className="dash-header">
        <div>
          <span className="ask-eyebrow">Live Data</span>
          <h2>Business Performance</h2>
          <p className="chart-subtitle">Revenue, profit, top products, and branch performance</p>
        </div>
      </div>

      {loading ? (
        <div className="dash-empty">Loading dashboard data…</div>
      ) : error || !data ? (
        <div className="dash-empty">Could not load dashboard — upload CSV files first.</div>
      ) : (
        <div className="dash-grid">

          {/* ── Panel 1: Employee Status Donut ── */}
          <div className="dash-panel">
            <p className="dash-panel-title">Employee Status</p>
            {segments.length === 0 ? (
              <div className="dash-no-data">No employee data</div>
            ) : (
              <div className="dash-donut-wrap">
                <svg viewBox="0 0 144 144" className="dash-donut-svg" aria-hidden="true">
                  {segments.map((s, i) => (
                    <path key={i} d={s.path} fill={s.color} className="dash-donut-seg"
                      style={{ animationDelay: `${i * 0.08}s` }} />
                  ))}
                  <text x={CX} y={CY - 7}  textAnchor="middle" className="dash-donut-num">{total}</text>
                  <text x={CX} y={CY + 11} textAnchor="middle" className="dash-donut-sub">Total</text>
                </svg>
                <div className="dash-donut-legend">
                  {segments.map((s, i) => (
                    <div key={i} className="dash-legend-row">
                      <span className="dash-legend-dot" style={{ background: s.color }} />
                      <span className="dash-legend-label">{s.label}</span>
                      <span className="dash-legend-count">{s.count}</span>
                      <span className="dash-legend-pct">{total > 0 ? ((s.count / total) * 100).toFixed(0) : 0}%</span>
                    </div>
                  ))}
                </div>
              </div>
            )}
          </div>

          {/* ── Panel 2: Best Seller Products ── */}
          <div className="dash-panel">
            <p className="dash-panel-title">Best Selling Products</p>
            {topSales.length === 0 ? (
              <div className="dash-no-data">No sales data</div>
            ) : (
              <div className="dash-product-list">
                {topSales.map((p, i) => (
                  <div key={i} className="dash-product-row" style={{ animationDelay: `${i * 0.07}s` }}>
                    <div className="dash-product-info">
                      <span className="dash-product-name">{p.product_name}</span>
                      <span className="dash-product-meta">{p.category} · {p.quantity} units</span>
                    </div>
                    <div className="dash-product-bar-wrap">
                      <div className="dash-product-bar"
                        style={{ width: `${(p.total_sales / maxSales) * 100}%`, background: PRODUCT_COLORS[i] }} />
                    </div>
                    <span className="dash-product-val">{fmt(p.total_sales)}</span>
                  </div>
                ))}
              </div>
            )}
          </div>

          {/* ── Panel 3: Best Profit Products ── */}
          <div className="dash-panel">
            <p className="dash-panel-title">Best Profit Products</p>
            {topProfit.length === 0 ? (
              <div className="dash-no-data">No sales data</div>
            ) : (
              <div className="dash-product-list">
                {topProfit.map((p, i) => (
                  <div key={i} className="dash-product-row" style={{ animationDelay: `${i * 0.07}s` }}>
                    <div className="dash-product-info">
                      <span className="dash-product-name">{p.product_name}</span>
                      <span className="dash-product-meta">{p.category} · {p.quantity} units</span>
                    </div>
                    <div className="dash-product-bar-wrap">
                      <div className="dash-product-bar"
                        style={{ width: `${(p.total_profit / maxProfit) * 100}%`, background: PRODUCT_COLORS[i] }} />
                    </div>
                    <span className="dash-product-val" style={{ color: "#059669" }}>{fmt(p.total_profit)}</span>
                  </div>
                ))}
              </div>
            )}
          </div>

          {/* ── Panel 4: Branch Revenue (full width) ── */}
          <div className="dash-panel dash-panel-full">
            <p className="dash-panel-title">Monthly Revenue by Branch</p>
            {branches.length === 0 ? (
              <div className="dash-no-data">No branch data</div>
            ) : (
              <div className="dash-branches">
                {branches.map(({ city, monthly_revenue_ils, employee_count }, i) => (
                  <div key={city} className="dash-branch-row">
                    <span className="dash-branch-name">{city}</span>
                    <div className="dash-branch-track">
                      <div className="dash-branch-bar"
                        style={{ width: `${(monthly_revenue_ils / maxRev) * 100}%`,
                          background: BRANCH_COLORS[i % BRANCH_COLORS.length],
                          animationDelay: `${i * 0.06}s` }} />
                    </div>
                    <span className="dash-branch-rev">{fmt(monthly_revenue_ils)}</span>
                    <span className="dash-branch-count">{employee_count} emp</span>
                  </div>
                ))}
              </div>
            )}
          </div>

        </div>
      )}
    </div>
  );
}

export default function Dashboard() {
  const [data, setData]       = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError]     = useState(null);

  const [wfData, setWfData]       = useState(null);
  const [wfLoading, setWfLoading] = useState(true);
  const [wfError, setWfError]     = useState(null);

  useEffect(() => {
    fetch("/platform/overview")
      .then(r => r.json())
      .then(d => { setData(d); setLoading(false); })
      .catch(e => { setError(e.message); setLoading(false); });

    fetch("/dashboard/workforce-intelligence")
      .then(r => r.json())
      .then(d => { setWfData(d); setWfLoading(false); })
      .catch(e => { setWfError(e.message); setWfLoading(false); });
  }, []);

  return (
    <>
      <BusinessPerformance data={data} loading={loading} error={error} />
      <WorkforceIntelligence data={wfData} loading={wfLoading} error={wfError} />
      <DigitalWorkforceHealth
        changes={wfData?.category_health_changes ?? []}
        trendDataAvailable={wfData?.trend_data_available ?? false}
        loading={wfLoading}
      />
      <DecisionCenter />
    </>
  );
}
