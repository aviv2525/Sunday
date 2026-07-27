import { useState } from "react";
import OnboardingWizard from "./OnboardingWizard";

export default function EmployeeSection({ onClose, onEmployeeAdded }) {
  const [password, setPassword] = useState("");
  const [authenticated, setAuthenticated] = useState(false);
  const [authError, setAuthError] = useState(false);

  const [employees, setEmployees] = useState([]);
  const [loading, setLoading] = useState(false);
  const [wizardOpen, setWizardOpen] = useState(false);
  const [resumeEmployee, setResumeEmployee] = useState(null);
  const [deletingId, setDeletingId] = useState(null);
  const [notice, setNotice] = useState(null);

  const fetchEmployees = async () => {
    setLoading(true);
    try {
      const res = await fetch("/employees");
      const data = await res.json();
      if (!res.ok) {
        setNotice({ ok: false, message: data.error || `Server error ${res.status}` });
      } else {
        setEmployees(data.employees ?? []);
      }
    } catch (err) {
      setNotice({ ok: false, message: `Could not load employees: ${err.message}` });
    } finally {
      setLoading(false);
    }
  };

  const handleAuth = (e) => {
    e.preventDefault();
    if (password === "manager") {
      setAuthenticated(true);
      fetchEmployees();
    } else {
      setAuthError(true);
      setPassword("");
    }
  };

  const handleDelete = async (employeeId, name) => {
    if (!window.confirm(`Mark employee "${name}" as inactive?`)) return;
    setDeletingId(employeeId);
    setNotice(null);
    try {
      const res = await fetch(`/employees/${employeeId}`, { method: "DELETE" });
      const data = await res.json();
      if (res.ok) {
        setNotice({ ok: true, message: `"${name}" marked inactive.` });
        fetchEmployees();
      } else {
        setNotice({ ok: false, message: data.error || "Failed to update employee." });
      }
    } catch (err) {
      setNotice({ ok: false, message: `Could not reach server: ${err.message}` });
    } finally {
      setDeletingId(null);
    }
  };

  const handleOnboardingComplete = () => {
    setWizardOpen(false);
    setResumeEmployee(null);
    setNotice({ ok: true, message: "Employee onboarded successfully." });
    fetchEmployees();
    onEmployeeAdded?.();
  };

  const handleResumeOnboarding = (emp) => {
    setResumeEmployee(emp);
    setWizardOpen(true);
    setNotice(null);
  };

  return (
    <div className="modal-overlay" onClick={onClose}>
      <div className="modal-panel" onClick={(e) => e.stopPropagation()}>

        {!authenticated ? (
          <>
            <button className="modal-close" onClick={onClose} title="Close">✕</button>
            <div className="modal-auth">
            <div className="modal-auth-icon">◉</div>
            <h2>Employee Management</h2>
            <p>Enter manager password to access employee data</p>
            <form onSubmit={handleAuth}>
              <input
                type="password"
                value={password}
                onChange={(e) => { setPassword(e.target.value); setAuthError(false); }}
                placeholder="Password"
                className={authError ? "auth-input-error" : ""}
                autoFocus
              />
              {authError && <span className="auth-error">Incorrect password</span>}
              <button className="primary-btn" type="submit" style={{ width: "100%", marginTop: 4 }}>
                Access
              </button>
            </form>
          </div>
          </>
        ) : (
          <>
            <div className="section-heading">
              <div>
                <h2>Employees</h2>
                <p>Manage your workforce across all branches.</p>
              </div>
              <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
                {!wizardOpen && employees.length > 0 && (
                  <span className="pill">{employees.length} employees</span>
                )}
                <button
                  className="primary-btn"
                  onClick={() => { setWizardOpen((o) => !o); setResumeEmployee(null); setNotice(null); }}
                  style={{ marginTop: 0, padding: "8px 18px", fontSize: 13 }}
                >
                  {wizardOpen ? "✕ Cancel" : "+ Add Employee"}
                </button>
                <button className="modal-close" onClick={onClose} title="Close" style={{ position: "static", flexShrink: 0 }}>✕</button>
              </div>
            </div>

            {notice && (
              <div className={`result-box ${notice.ok ? "success" : "error"}`}>
                {notice.message}
              </div>
            )}

            {wizardOpen ? (
              <OnboardingWizard
                resumeEmployee={resumeEmployee}
                onCancel={() => { setWizardOpen(false); setResumeEmployee(null); }}
                onComplete={handleOnboardingComplete}
              />
            ) : loading ? (
              <div className="emp-empty">Loading employees…</div>
            ) : employees.length === 0 ? (
              <div className="emp-empty">No employee data yet. Click "+ Add Employee" to onboard your first employee.</div>
            ) : (
              <div className="emp-table-wrap">
                <table className="emp-table">
                  <thead>
                    <tr>
                      <th>ID</th>
                      <th>Name</th>
                      <th>Role</th>
                      <th>Branch</th>
                      <th>City</th>
                      <th>Age</th>
                      <th>Gender</th>
                      <th>Tenure</th>
                      <th>Score</th>
                      <th>Digital Twin Score</th>
                      <th>Confidence</th>
                      <th>Status</th>
                      <th></th>
                    </tr>
                  </thead>
                  <tbody>
                    {employees.map((emp) => (
                      <tr key={emp.employee_id}>
                        <td className="emp-id">#{emp.employee_id}</td>
                        <td className="emp-name">{emp.full_name}</td>
                        <td>{emp.role}</td>
                        <td>{emp.branch_id}</td>
                        <td>{emp.branch_city}</td>
                        <td>{emp.age}</td>
                        <td>{emp.gender}</td>
                        <td>{emp.tenure_months}mo</td>
                        <td>
                          <span className="score-badge">{Number(emp.performance_score).toFixed(1)}</span>
                        </td>
                        <td>
                          {emp.overall_twin_score != null ? Number(emp.overall_twin_score).toFixed(1) : "—"}
                        </td>
                        <td>
                          {emp.profile_confidence != null ? `${Math.round(Number(emp.profile_confidence) * 100)}%` : "—"}
                        </td>
                        <td>
                          <span className={`status-badge status-${(emp.status ?? "").toLowerCase().replace(/\s+/g, "-")}`}>
                            {emp.status}
                          </span>
                        </td>
                        <td>
                          {emp.status === "pending" && (
                            <button
                              className="resume-btn"
                              onClick={() => handleResumeOnboarding(emp)}
                              title="Complete the onboarding questionnaire to generate this employee's Digital Twin"
                            >
                              Resume Onboarding
                            </button>
                          )}
                          <button
                            className="delete-btn"
                            onClick={() => handleDelete(emp.employee_id, emp.full_name)}
                            disabled={deletingId === emp.employee_id || emp.status === "inactive"}
                            title={emp.status === "inactive" ? "Already inactive" : "Mark inactive"}
                          >
                            {deletingId === emp.employee_id ? "…" : "✕"}
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </>
        )}
      </div>
    </div>
  );
}
