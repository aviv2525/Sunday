import AvatarIllustration, { EMPLOYEE_AVATAR_PRESETS } from "./AvatarIllustration";

const ROLE_LABELS = { shift_manager: "Shift Manager", employee: "Employee" };

function PersonIcon() {
  return (
    <svg className="employee-card-avatar-icon" width="24" height="24" viewBox="0 0 24 24" fill="none" aria-hidden="true">
      <circle cx="12" cy="8" r="4.5" fill="currentColor" />
      <path d="M3.5 21c0-4.7 3.8-7.5 8.5-7.5s8.5 2.8 8.5 7.5" fill="currentColor" />
    </svg>
  );
}

function scoreTone(score) {
  if (score == null) return "neutral";
  if (score >= 80) return "good";
  if (score >= 60) return "ok";
  return "low";
}

function ScoreRing({ score }) {
  const value = score ?? 0;
  const circumference = 2 * Math.PI * 26;
  const offset = circumference * (1 - value / 100);
  return (
    <div className={`twin-score-ring twin-score-ring-${scoreTone(score)}`}>
      <svg width="64" height="64" viewBox="0 0 64 64">
        <circle cx="32" cy="32" r="26" className="twin-score-ring-track" strokeWidth="6" fill="none" />
        <circle
          cx="32" cy="32" r="26" className="twin-score-ring-value" strokeWidth="6" fill="none"
          strokeDasharray={circumference} strokeDashoffset={offset} strokeLinecap="round"
          transform="rotate(-90 32 32)"
        />
      </svg>
      <span className="twin-score-ring-label">{score != null ? Math.round(score) : "—"}</span>
    </div>
  );
}

function MiniBar({ label, value }) {
  return (
    <div className="employee-card-minibar">
      <span className="employee-card-minibar-label">{label}</span>
      <div className="employee-card-minibar-track">
        <div className={`employee-card-minibar-fill tone-${scoreTone(value)}`} style={{ width: `${Math.min(100, value ?? 0)}%` }} />
      </div>
      <span className="employee-card-minibar-value">{value != null ? Math.round(value) : "—"}</span>
    </div>
  );
}

/**
 * Rich visual employee card -- replaces raw JSON/table rows in the new
 * Digital Twins page. Every field comes straight from GET /employees
 * (already merges the Employee record with its Digital Twin summary).
 */
export default function EmployeeCard({ employee, onClick, selected }) {
  const confidence = employee.profile_confidence;
  const confidencePct = confidence != null ? Math.round(confidence * 100) : null;

  return (
    <button
      type="button"
      className={`employee-card${selected ? " employee-card-selected" : ""}`}
      onClick={() => onClick?.(employee)}
    >
      <div className="employee-card-top">
        <div className="employee-card-avatar">
          {EMPLOYEE_AVATAR_PRESETS[employee.employee_id] ? (
            <AvatarIllustration {...EMPLOYEE_AVATAR_PRESETS[employee.employee_id]} />
          ) : (
            <PersonIcon />
          )}
        </div>
        <div className="employee-card-identity">
          <span className="employee-card-name">{employee.full_name}</span>
          <span className={`employee-card-role role-${employee.role}`}>
            {ROLE_LABELS[employee.role] ?? employee.role}
          </span>
          <span className="employee-card-meta">{employee.branch_city ?? "—"} · #{employee.employee_id}</span>
        </div>
        <ScoreRing score={employee.overall_twin_score} />
      </div>

      <div className="employee-card-body">
        <MiniBar label="Sales readiness" value={employee.sales_readiness_score} />
        <MiniBar label="Reliability" value={employee.reliability_score} />
        <MiniBar label="Customer service" value={employee.customer_service_score} />
      </div>

      <div className="employee-card-footer">
        {confidencePct != null ? (
          <span className={`confidence-pill confidence-${scoreTone(confidencePct)}`}>
            {confidencePct}% Twin confidence
          </span>
        ) : (
          <span className="confidence-pill confidence-neutral">No Digital Twin yet</span>
        )}
        {employee.status && employee.status !== "active" && (
          <span className="employee-card-status">{employee.status}</span>
        )}
      </div>
    </button>
  );
}
