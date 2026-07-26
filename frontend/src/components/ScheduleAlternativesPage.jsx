import { useEffect, useState } from "react";
import ScheduleComparisonCards from "./ScheduleComparisonCards";

/**
 * Browse previously-generated scheduling cycles and inspect their
 * alternatives -- distinct from Weekly Planning, which generates a new
 * cycle. Reuses the same ScheduleComparisonCards presentation.
 */
export default function ScheduleAlternativesPage({ onRunSimulation }) {
  const [cycles, setCycles] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [selectedCycleId, setSelectedCycleId] = useState(null);
  const [schedules, setSchedules] = useState(null);
  const [selectingId, setSelectingId] = useState(null);

  useEffect(() => {
    fetch("/weekly-schedules/cycles")
      .then((r) => r.json())
      .then((data) => {
        if (data.error) throw new Error(data.error);
        setCycles(data.scheduling_cycles ?? []);
      })
      .catch((err) => setError(err.message))
      .finally(() => setLoading(false));
  }, []);

  const openCycle = async (cycleId) => {
    setSelectedCycleId(cycleId);
    setSchedules(null);
    try {
      const res = await fetch(`/weekly-schedules/cycles/${cycleId}`);
      const data = await res.json();
      setSchedules(data.schedules ?? []);
    } catch (err) {
      setError(err.message);
    }
  };

  const handleSelect = async (schedule) => {
    setSelectingId(schedule.schedule_id);
    try {
      const res = await fetch(`/weekly-schedules/${schedule.schedule_id}/select`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ selected_by: "Manager" }),
      });
      if (res.ok) {
        setSchedules((prev) => prev.map((s) => ({ ...s, status: s.schedule_id === schedule.schedule_id ? "selected" : "candidate" })));
      }
    } finally {
      setSelectingId(null);
    }
  };

  return (
    <div className="page-shell">
      <div className="page-header">
        <div>
          <h1>Schedule Alternatives</h1>
          <p>Every scheduling cycle the Planning Engine has produced -- open one to compare its Optimal Balanced and Financial Balanced alternatives.</p>
        </div>
      </div>

      {loading && <div className="dash-no-data">Loading scheduling cycles…</div>}
      {error && <div className="result-box error">{error}</div>}

      {!loading && !selectedCycleId && (
        <div className="employee-card-grid">
          {cycles.map((cycle) => (
            <button key={cycle.scheduling_cycle_id} className="employee-card" onClick={() => openCycle(cycle.scheduling_cycle_id)}>
              <div className="employee-card-top">
                <div className="employee-card-avatar">{cycle.branch_city?.[0] ?? "?"}</div>
                <div className="employee-card-identity">
                  <span className="employee-card-name">{cycle.branch_city}</span>
                  <span className="employee-card-meta">Week of {cycle.week_start}</span>
                  <span className="employee-card-meta">{cycle.scheduling_cycle_id} · {cycle.status}</span>
                </div>
              </div>
            </button>
          ))}
          {cycles.length === 0 && <div className="dash-no-data">No scheduling cycles generated yet -- try Weekly Planning.</div>}
        </div>
      )}

      {selectedCycleId && (
        <div>
          <button type="button" className="secondary-btn" onClick={() => setSelectedCycleId(null)} style={{ marginBottom: 16 }}>
            ← Back to Cycles
          </button>
          {schedules === null ? (
            <div className="dash-no-data">Loading alternatives…</div>
          ) : (
            <ScheduleComparisonCards schedules={schedules} onSelect={handleSelect} onRunSimulation={onRunSimulation} selectingId={selectingId} />
          )}
        </div>
      )}
    </div>
  );
}
