import { useEffect, useState } from "react";

const ROLES = ["shift_manager", "employee"];
const ROLE_LABELS = { shift_manager: "Shift Manager", employee: "Employee" };
const GENDERS = ["Male", "Female", "Other"];
const FALLBACK_CITIES = ["Tel Aviv", "Ramat Gan", "Rishon LeZion", "Jerusalem", "Haifa", "Beer Sheva", "Netanya", "Eilat"];

const EMPTY_DETAILS = { full_name: "", gender: "Male", age: "", role: "", branch_id: "" };

const STEPS = [
  { n: 1, label: "Employee Details", who: "Manager" },
  { n: 2, label: "Questionnaire", who: "Employee" },
  { n: 3, label: "Review", who: "Manager" },
  { n: 4, label: "Result", who: "" },
];

function getBranchCity(b) {
  return b.branch_city ?? b.city ?? "";
}

export default function OnboardingWizard({ onCancel, onComplete, resumeEmployee }) {
  // Resuming a previously-created "pending_questionnaire" employee skips
  // Step 1 (their basic details were already submitted and saved) and
  // starts straight at the Questionnaire step.
  const [step, setStep] = useState(resumeEmployee ? 2 : 1);

  const [branches, setBranches] = useState([]);
  const [catalog, setCatalog] = useState(null);
  const [catalogError, setCatalogError] = useState(null);

  const [details, setDetails] = useState(() =>
    resumeEmployee
      ? {
          full_name: resumeEmployee.full_name ?? "",
          gender: resumeEmployee.gender ?? "Male",
          age: resumeEmployee.age ?? "",
          role: resumeEmployee.role ?? "",
          branch_id: resumeEmployee.branch_id ?? "",
        }
      : EMPTY_DETAILS
  );
  const [startSubmitting, setStartSubmitting] = useState(false);
  const [startError, setStartError] = useState(null);

  const [employeeId, setEmployeeId] = useState(resumeEmployee?.employee_id ?? null);
  const [answers, setAnswers] = useState({});

  const [answersSubmitting, setAnswersSubmitting] = useState(false);
  const [answersError, setAnswersError] = useState(null);
  const [result, setResult] = useState(null);

  useEffect(() => {
    fetch("/branches")
      .then((r) => r.json())
      .then((data) => setBranches(data.branches ?? []))
      .catch(() => { /* form still works with fallback city list */ });

    fetch("/onboarding/questionnaire")
      .then((r) => r.json())
      .then((data) => {
        if (data.sections) setCatalog(data);
        else setCatalogError("Could not load the questionnaire catalog.");
      })
      .catch((err) => setCatalogError(`Could not load the questionnaire catalog: ${err.message}`));
  }, []);

  const totalQuestions = catalog
    ? catalog.sections.reduce((sum, s) => sum + s.questions.length, 0)
    : 0;
  const answeredCount = Object.keys(answers).length;

  const cityOptions = branches.length > 0
    ? branches.map((b) => ({ id: b.branch_id, city: getBranchCity(b) }))
    : FALLBACK_CITIES.map((city, i) => ({ id: i + 1, city }));

  const detailsField = (key) => (e) => setDetails((d) => ({ ...d, [key]: e.target.value }));

  const detailsValid =
    details.full_name.trim() &&
    details.gender &&
    details.age !== "" &&
    Number(details.age) >= 16 &&
    Number(details.age) <= 80 &&
    details.role &&
    details.branch_id;

  const handleStartSubmit = async (e) => {
    e.preventDefault();
    if (!detailsValid) return;
    setStartSubmitting(true);
    setStartError(null);
    try {
      const selectedBranch = cityOptions.find((c) => String(c.id) === String(details.branch_id));
      const res = await fetch("/onboarding/start", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          full_name: details.full_name.trim(),
          gender: details.gender,
          age: Number(details.age),
          role: details.role,
          branch_id: Number(details.branch_id),
          branch_city: selectedBranch?.city ?? "",
        }),
      });
      const data = await res.json();
      if (res.ok) {
        setEmployeeId(data.employee_id);
        setStep(2);
      } else {
        setStartError(data.errors ? data.errors.join(" · ") : data.error || `Server error ${res.status}`);
      }
    } catch (err) {
      setStartError(`Could not reach server: ${err.message}`);
    } finally {
      setStartSubmitting(false);
    }
  };

  const handleAnswerChange = (questionId, value) => {
    setAnswers((prev) => ({ ...prev, [questionId]: value }));
  };

  const handleSubmitAnswers = async () => {
    setAnswersSubmitting(true);
    setAnswersError(null);
    try {
      const payload = {
        answers: Object.entries(answers).map(([question_id, answer]) => ({ question_id, answer })),
      };
      const res = await fetch(`/onboarding/${employeeId}/answers`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const data = await res.json();
      if (res.ok) {
        setResult(data);
        setStep(4);
      } else {
        setAnswersError(data.errors ? data.errors.join(" · ") : data.error || `Server error ${res.status}`);
      }
    } catch (err) {
      setAnswersError(`Could not reach server: ${err.message}`);
    } finally {
      setAnswersSubmitting(false);
    }
  };

  const categoryLabels = {
    sales_readiness: "Sales Readiness",
    customer_service: "Customer Service",
    reliability: "Reliability",
    teamwork: "Teamwork",
    initiative: "Initiative",
    availability: "Availability",
    retention_intent: "Retention Intent",
    physical_readiness: "Physical Readiness",
  };

  return (
    <div className="wizard">
      <div className="wizard-steps">
        {STEPS.map((s) => (
          <div key={s.n} className={`wizard-step ${s.n === step ? "active" : s.n < step ? "done" : ""}`}>
            <span className="wizard-step-num">{s.n < step ? "✓" : s.n}</span>
            <span className="wizard-step-label">
              {s.label}
              {s.who && <span className="wizard-step-who">{s.who}</span>}
            </span>
          </div>
        ))}
      </div>

      {/* ── Step 1: Manager — Employee Details ── */}
      {step === 1 && (
        <form onSubmit={handleStartSubmit} className="emp-form">
          <p className="wizard-step-intro">Manager: enter the new employee's basic details.</p>
          {startError && <div className="result-box error">{startError}</div>}
          <div className="emp-form-grid">
            <label>
              Full Name
              <input required value={details.full_name} onChange={detailsField("full_name")} placeholder="e.g. Sara Cohen" />
            </label>
            <label>
              Gender
              <select value={details.gender} onChange={detailsField("gender")}>
                {GENDERS.map((g) => <option key={g}>{g}</option>)}
              </select>
            </label>
            <label>
              Age
              <input type="number" required min={16} max={80} step={1} value={details.age} onChange={detailsField("age")} placeholder="e.g. 24" />
            </label>
            <label>
              Role
              <select required value={details.role} onChange={detailsField("role")}>
                <option value="">Select role…</option>
                {ROLES.map((r) => <option key={r} value={r}>{ROLE_LABELS[r]}</option>)}
              </select>
            </label>
            <label>
              Branch
              <select required value={details.branch_id} onChange={detailsField("branch_id")}>
                <option value="">Select branch…</option>
                {cityOptions.map((c) => <option key={c.id} value={c.id}>{c.city}</option>)}
              </select>
            </label>
          </div>
          <div className="wizard-actions">
            <button type="button" className="secondary-btn" onClick={onCancel}>Cancel</button>
            <button className="primary-btn" type="submit" disabled={!detailsValid || startSubmitting} style={{ marginTop: 0 }}>
              {startSubmitting ? "Creating…" : "Next: Questionnaire →"}
            </button>
          </div>
        </form>
      )}

      {/* ── Step 2: Employee — Questionnaire ── */}
      {step === 2 && (
        <div>
          <div className="wizard-banner">
            This section should be completed by the employee. Please hand the device to
            <strong> {details.full_name}</strong>.
          </div>

          {catalogError && <div className="result-box error">{catalogError}</div>}

          {!catalog ? (
            <div className="emp-empty">Loading questionnaire…</div>
          ) : (
            <>
              <div className="wizard-progress">
                <div className="wizard-progress-track">
                  <div className="wizard-progress-fill" style={{ width: `${(answeredCount / totalQuestions) * 100}%` }} />
                </div>
                <span className="wizard-progress-label">{answeredCount} / {totalQuestions} answered</span>
              </div>

              {catalog.sections.map((section) => (
                <div key={section.name} className="wizard-section">
                  <h3>{section.name}</h3>
                  {section.questions.map((q) => (
                    <div key={q.question_id} className="wizard-question">
                      <p className="wizard-question-text">{q.question}</p>
                      <div className="wizard-options">
                        {q.allowed_options.map((option) => (
                          <label key={option} className={`wizard-option ${answers[q.question_id] === option ? "selected" : ""}`}>
                            <input
                              type="radio"
                              name={q.question_id}
                              value={option}
                              checked={answers[q.question_id] === option}
                              onChange={() => handleAnswerChange(q.question_id, option)}
                            />
                            {option}
                          </label>
                        ))}
                      </div>
                    </div>
                  ))}
                </div>
              ))}
            </>
          )}

          <div className="wizard-actions">
            <button type="button" className="secondary-btn" onClick={onCancel}>Cancel</button>
            <button
              type="button"
              className="primary-btn"
              style={{ marginTop: 0 }}
              disabled={!catalog || answeredCount !== totalQuestions}
              onClick={() => setStep(3)}
            >
              Next: Review →
            </button>
          </div>
        </div>
      )}

      {/* ── Step 3: Review (manager-facing) ── */}
      {step === 3 && (
        <div>
          <p className="wizard-step-intro">Manager: confirm the details below before generating the Digital Twin.</p>

          {answersError && <div className="result-box error">{answersError}</div>}

          <div className="wizard-review-card">
            <div className="wizard-review-row"><span>Employee ID</span><strong>#{employeeId}</strong></div>
            <div className="wizard-review-row"><span>Full Name</span><strong>{details.full_name}</strong></div>
            <div className="wizard-review-row"><span>Role</span><strong>{details.role}</strong></div>
            <div className="wizard-review-row"><span>Branch</span><strong>{cityOptions.find((c) => String(c.id) === String(details.branch_id))?.city}</strong></div>
            <div className="wizard-review-row"><span>Age / Gender</span><strong>{details.age} · {details.gender}</strong></div>
            <div className="wizard-review-row"><span>Questionnaire</span><strong>{answeredCount} / {totalQuestions} answered</strong></div>
          </div>

          <div className="wizard-actions">
            <button type="button" className="secondary-btn" onClick={() => setStep(2)} disabled={answersSubmitting}>← Back to Questionnaire</button>
            <button
              type="button"
              className="primary-btn"
              style={{ marginTop: 0 }}
              disabled={answersSubmitting}
              onClick={handleSubmitAnswers}
            >
              {answersSubmitting ? "Generating Digital Twin…" : "Submit & Generate Digital Twin"}
            </button>
          </div>
        </div>
      )}

      {/* ── Step 4: Result ── */}
      {step === 4 && result && (
        <div>
          <div className="result-box success">
            Employee #{result.employee.employee_id} ({result.employee.full_name}) is now active
            with an initial Digital Twin, based on {result.answers_saved} questionnaire answers.
          </div>

          <div className="wizard-review-card">
            <div className="wizard-review-row">
              <span>Overall Digital Twin Score</span>
              <strong className="score-badge">{Number(result.digital_twin.overall_twin_score).toFixed(1)}</strong>
            </div>
            <div className="wizard-review-row">
              <span>Confidence</span>
              <strong className="score-badge">{Math.round(result.digital_twin.profile_confidence * 100)}%</strong>
            </div>
          </div>

          <div className="wizard-score-grid">
            {Object.keys(categoryLabels).map((category) => (
              <div key={category} className="wizard-score-card">
                <span className="wizard-score-label">{categoryLabels[category]}</span>
                <span className="wizard-score-value">{Number(result.digital_twin[`${category}_score`]).toFixed(1)}</span>
              </div>
            ))}
          </div>

          <div className="wizard-actions">
            <button type="button" className="primary-btn" style={{ marginTop: 0 }} onClick={onComplete}>
              Done
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
