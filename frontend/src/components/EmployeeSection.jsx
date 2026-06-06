import { useState, useEffect } from "react";

const ROLES = ["Cashier", "Team Leader", "Branch Manager", "Stock Controller", "Sales Associate"];
const STATUSES = ["Active", "Inactive", "On Leave"];
const GENDERS = ["Male", "Female", "Other"];

const EMPTY_FORM = {
  full_name: "",
  gender: "Male",
  age: "",
  role: "",
  branch_id: "",
  branch_city: "",
  tenure_months: "",
  performance_score: "",
  status: "Active",
};

// branch_city → branch_id lookup, built from /branches response
function buildCityMap(branches) {
  return Object.fromEntries(branches.map((b) => [b.branch_city, b.branch_id]));
}

export default function EmployeeSection({ onClose }) {
  const [password, setPassword] = useState("");
  const [authenticated, setAuthenticated] = useState(false);
  const [authError, setAuthError] = useState(false);

  const [employees, setEmployees] = useState([]);
  const [branches, setBranches] = useState([]);
  const [cityMap, setCityMap] = useState({});
  const [loading, setLoading] = useState(false);
  const [addOpen, setAddOpen] = useState(false);
  const [form, setForm] = useState(EMPTY_FORM);
  const [saving, setSaving] = useState(false);
  const [deletingId, setDeletingId] = useState(null);
  const [notice, setNotice] = useState(null);

  const fetchBranches = async () => {
    try {
      const res = await fetch("/branches");
      const data = await res.json();
      const list = data.branches ?? [];
      setBranches(list);
      setCityMap(buildCityMap(list));
    } catch {
      // branches list unavailable — form still works with manual input fallback
    }
  };

  const fetchEmployees = async () => {
    setLoading(true);
    try {
      const res = await fetch("/employees");
      const data = await res.json();
      setEmployees(data.employees ?? []);
    } catch {
      setNotice({ ok: false, message: "Could not load employees." });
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

  const field = (key) => (e) => setForm((f) => ({ ...f, [key]: e.target.value }));

  const handleCityChange = (e) => {
    const city = e.target.value;
    setForm((f) => ({
      ...f,
      branch_city: city,
      branch_id: cityMap[city] ?? "",
    }));
  };

  const handleAdd = async (e) => {
    e.preventDefault();
    setSaving(true);
    setNotice(null);
    try {
      const res = await fetch("/employees/add", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          ...form,
          age: Number(form.age),
          branch_id: Number(form.branch_id),
          tenure_months: Number(form.tenure_months),
          performance_score: parseFloat(form.performance_score),
        }),
      });
      const data = await res.json();
      if (res.ok) {
        setNotice({ ok: true, message: `"${form.full_name}" added successfully.` });
        setForm(EMPTY_FORM);
        setAddOpen(false);
        fetchEmployees();
      } else {
        setNotice({ ok: false, message: data.error || "Failed to add employee." });
      }
    } catch {
      setNotice({ ok: false, message: "Could not reach server." });
    } finally {
      setSaving(false);
    }
  };

  const handleDelete = async (employeeId, name) => {
    if (!window.confirm(`Delete employee "${name}"?`)) return;
    setDeletingId(employeeId);
    setNotice(null);
    try {
      const res = await fetch(`/employees/${employeeId}`, { method: "DELETE" });
      const data = await res.json();
      if (res.ok) {
        setNotice({ ok: true, message: `"${name}" deleted.` });
        setEmployees((prev) => prev.filter((e) => e.employee_id !== employeeId));
      } else {
        setNotice({ ok: false, message: data.error || "Failed to delete." });
      }
    } catch {
      setNotice({ ok: false, message: "Could not reach server." });
    } finally {
      setDeletingId(null);
    }
  };

  return (
    <div className="modal-overlay" onClick={onClose}>
      <div className="modal-panel" onClick={(e) => e.stopPropagation()}>
        <button className="modal-close" onClick={onClose} title="Close">✕</button>

        {!authenticated ? (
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
        ) : (
          <>
            <div className="section-heading">
              <div>
                <h2>Employees</h2>
                <p>Manage your workforce across all branches.</p>
              </div>
              <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
                {employees.length > 0 && (
                  <span className="pill">{employees.length} employees</span>
                )}
                <button
                  className="primary-btn"
                  onClick={() => { setAddOpen((o) => !o); setNotice(null); }}
                  style={{ marginTop: 0, padding: "8px 18px", fontSize: 13 }}
                >
                  {addOpen ? "✕ Cancel" : "+ Add Employee"}
                </button>
              </div>
            </div>

            {notice && (
              <div className={`result-box ${notice.ok ? "success" : "error"}`}>
                {notice.message}
              </div>
            )}

            {addOpen && (
              <form onSubmit={handleAdd} className="emp-form">
                <div className="emp-form-grid">
                  <label>
                    Full Name
                    <input required value={form.full_name} onChange={field("full_name")} placeholder="e.g. Sara Cohen" />
                  </label>
                  <label>
                    Gender
                    <select value={form.gender} onChange={field("gender")}>
                      {GENDERS.map((g) => <option key={g}>{g}</option>)}
                    </select>
                  </label>
                  <label>
                    Age
                    <input type="number" required min={18} max={70} value={form.age} onChange={field("age")} placeholder="e.g. 28" />
                  </label>
                  <label>
                    Role
                    <input required value={form.role} onChange={field("role")} placeholder="e.g. Cashier" list="roles-list" />
                    <datalist id="roles-list">
                      {ROLES.map((r) => <option key={r} value={r} />)}
                    </datalist>
                  </label>
                  <label>
                    Branch City
                    {branches.length > 0 ? (
                      <select required value={form.branch_city} onChange={handleCityChange}>
                        <option value="">Select city…</option>
                        {branches.map((b) => (
                          <option key={b.branch_id} value={b.branch_city}>{b.branch_city}</option>
                        ))}
                      </select>
                    ) : (
                      <input required value={form.branch_city} onChange={field("branch_city")} placeholder="e.g. Tel Aviv" />
                    )}
                  </label>
                  <label style={{ opacity: 0.5 }}>
                    Branch ID
                    <input
                      readOnly
                      value={form.branch_id || "auto"}
                      tabIndex={-1}
                      style={{ cursor: "default", background: "rgba(0,0,0,0.04)" }}
                    />
                  </label>
                  <label>
                    Tenure (months)
                    <input type="number" required min={0} value={form.tenure_months} onChange={field("tenure_months")} placeholder="e.g. 12" />
                  </label>
                  <label>
                    Performance Score
                    <input type="number" required min={0} max={5} step={0.1} value={form.performance_score} onChange={field("performance_score")} placeholder="0.0 – 5.0" />
                  </label>
                  <label>
                    Status
                    <select value={form.status} onChange={field("status")}>
                      {STATUSES.map((s) => <option key={s}>{s}</option>)}
                    </select>
                  </label>
                </div>
                <button className="primary-btn" type="submit" disabled={saving} style={{ marginTop: 16 }}>
                  {saving ? "Saving…" : "Save Employee"}
                </button>
              </form>
            )}

            {loading ? (
              <div className="emp-empty">Loading employees…</div>
            ) : employees.length === 0 ? (
              <div className="emp-empty">No employee data. Upload an employees CSV first.</div>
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
                          <span className={`status-badge status-${(emp.status ?? "").toLowerCase().replace(/\s+/g, "-")}`}>
                            {emp.status}
                          </span>
                        </td>
                        <td>
                          {/* <button
                            className="delete-btn"
                            onClick={() => handleDelete(emp.employee_id, emp.full_name)}
                            disabled={deletingId === emp.employee_id}
                            title="Delete employee"
                          >
                            {deletingId === emp.employee_id ? "…" : "✕"}
                          </button> */}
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
