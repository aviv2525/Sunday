import { useState, useEffect } from "react";
import ShiftSubmissionsModal from "./ShiftSubmissionsModal";
import WeeklyScheduleModal from "./WeeklyScheduleModal";
import ShiftSimulationModal from "./ShiftSimulationModal";

// Step 12: the primary Decision Center flow is full weekly schedule
// generation, not a single shift. "Compare Schedules" and "Select Work
// Schedule" are shown as reached together once schedules exist for the
// current batch -- there's no separate "currently comparing" persisted
// state, comparison happens live inside WeeklyScheduleModal.
const WORKFLOW_STAGES = [
  "Upload Shift Submissions",
  "Review and Confirm",
  "Generate Weekly Schedules",
  "Compare Schedules",
  "Select Work Schedule",
  "Ready for Simulation",
];

export default function DecisionCenter() {
  const [submissionsOpen, setSubmissionsOpen] = useState(false);
  const [weeklyScheduleOpen, setWeeklyScheduleOpen] = useState(false);

  const [latestBatch, setLatestBatch] = useState(null);
  const [batchLoading, setBatchLoading] = useState(true);
  const [latestCycle, setLatestCycle] = useState(null);
  const [cycleLoading, setCycleLoading] = useState(true);
  const [selectedScheduleId, setSelectedScheduleId] = useState(null);
  const [simulationOpen, setSimulationOpen] = useState(false);

  // No synchronous setState here -- both loading flags start true via their
  // initial state, and every setState below happens inside a fetch
  // callback, not the effect body itself.
  const fetchLatestBatch = () => {
    fetch("/shift-submissions")
      .then((r) => r.json())
      .then((data) => {
        const batches = data.batches ?? [];
        setLatestBatch(batches[0] ?? null);
        setBatchLoading(false);
      })
      .catch(() => setBatchLoading(false));
  };

  const fetchLatestCycle = () => {
    fetch("/weekly-schedules/cycles")
      .then((r) => r.json())
      .then((data) => {
        const cycles = data.scheduling_cycles ?? [];
        const cycle = cycles[0] ?? null;
        setLatestCycle(cycle);
        setCycleLoading(false);
        if (cycle?.status === "schedule_selected") {
          fetch(`/weekly-schedules/cycles/${cycle.scheduling_cycle_id}`)
            .then((r) => r.json())
            .then((detail) => {
              const selected = (detail.schedules ?? []).find((s) => s.status === "selected");
              setSelectedScheduleId(selected?.schedule_id ?? null);
            })
            .catch(() => setSelectedScheduleId(null));
        } else {
          setSelectedScheduleId(null);
        }
      })
      .catch(() => setCycleLoading(false));
  };

  useEffect(() => {
    fetchLatestBatch();
    fetchLatestCycle();
  }, []);

  const cycleMatchesLatestBatch = latestCycle && latestBatch && latestCycle.submission_batch_id === latestBatch.batch_id;

  let currentStageIndex = 0;
  if (latestBatch) {
    currentStageIndex = latestBatch.status === "confirmed" ? 2 : 1;
  }
  if (cycleMatchesLatestBatch) {
    currentStageIndex = latestCycle.status === "schedule_selected" ? 5 : 4;
  }

  return (
    <div className="card dashboard-card" id="decision-center">
      {submissionsOpen && (
        <ShiftSubmissionsModal
          onClose={() => { setSubmissionsOpen(false); fetchLatestBatch(); }}
          onConfirmed={fetchLatestBatch}
        />
      )}
      {weeklyScheduleOpen && (
        <WeeklyScheduleModal
          latestBatch={latestBatch}
          onClose={() => { setWeeklyScheduleOpen(false); fetchLatestCycle(); }}
          onScheduleSelected={fetchLatestCycle}
        />
      )}
      {simulationOpen && (
        <ShiftSimulationModal
          selectedScheduleId={selectedScheduleId}
          latestCycle={latestCycle}
          onClose={() => setSimulationOpen(false)}
        />
      )}

      <div className="dash-header">
        <div>
          <span className="ask-eyebrow">Scheduling</span>
          <h2>Decision Center</h2>
          <p className="chart-subtitle">Upload availability, generate a complete weekly schedule, and select one to publish</p>
        </div>
        <div className="dash-header-actions">
          <button className="secondary-btn" onClick={() => setSubmissionsOpen(true)}>
            ▤ Shift Submissions
          </button>
          <button className="secondary-btn" onClick={() => setSimulationOpen(true)}>
            ▶ Simulate a Schedule
          </button>
          <button className="run-virtual-shift-btn" onClick={() => setWeeklyScheduleOpen(true)}>
            ▶ Generate Weekly Schedules
          </button>
        </div>
      </div>

      <div className="wizard-steps" style={{ marginBottom: 20 }}>
        {WORKFLOW_STAGES.map((label, i) => {
          const state = i < currentStageIndex ? "done" : i === currentStageIndex ? "active" : "";
          return (
            <div key={label} className={`wizard-step ${state}`}>
              <span className="wizard-step-num">{i < currentStageIndex ? "✓" : i + 1}</span>
              <span className="wizard-step-label">{label}</span>
            </div>
          );
        })}
      </div>

      {!batchLoading && latestBatch && (
        <div className="result-box info" style={{ marginBottom: 16 }}>
          Latest submission batch: week of {latestBatch.week ?? "—"}, status{" "}
          <strong>{latestBatch.status}</strong>
          {latestBatch.status === "pending_review" && " — open Shift Submissions to review and confirm it."}
        </div>
      )}

      {!cycleLoading && cycleMatchesLatestBatch && (
        <div className="dash-panel dash-panel-full" style={{ marginBottom: 16 }}>
          <p className="dash-panel-title">
            Latest Scheduling Cycle — {latestCycle.branch_city}, week of {latestCycle.week_start}
          </p>
          <div className="wf-stat-grid">
            <div className="wf-stat-tile" style={{ "--accent-color": "#2563eb" }}>
              <span className="wf-stat-value">{latestCycle.schedule_count}</span>
              <span className="wf-stat-label">Schedule Alternatives</span>
            </div>
            <div className="wf-stat-tile" style={{ "--accent-color": "#059669" }}>
              <span className="wf-stat-value">{latestCycle.status === "schedule_selected" ? "Selected" : "Pending Selection"}</span>
              <span className="wf-stat-label">Status</span>
            </div>
          </div>
          <div className="wizard-actions" style={{ justifyContent: "flex-end" }}>
            <button className="secondary-btn" onClick={() => setWeeklyScheduleOpen(true)}>
              {latestCycle.status === "schedule_selected" ? "View Schedules" : "Compare & Select"}
            </button>
            {latestCycle.status === "schedule_selected" && selectedScheduleId && (
              <button className="run-virtual-shift-btn" style={{ marginTop: 0 }} onClick={() => setSimulationOpen(true)}>
                ▶ Run Virtual Shift Simulation
              </button>
            )}
          </div>
        </div>
      )}

      {!latestBatch && !batchLoading && (
        <div className="dash-no-data">
          No shift submissions uploaded yet. Open "Shift Submissions" to upload this week's employee
          availability, then generate weekly schedules here.
        </div>
      )}
    </div>
  );
}
