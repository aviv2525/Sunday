import { useState, useRef } from "react";

const KNOWN_FIELDS = [
  "branches", "employees", "products", "branch_inventory",
  "shifts", "shift_requests", "sales", "daily_branch_cash",
];

function guessField(filename) {
  const base = filename.toLowerCase().replace(/\.csv$/i, "").replace(/[\s-]/g, "_");
  return KNOWN_FIELDS.find((f) => base.includes(f)) ?? base;
}

function UploadSection() {
  const [files, setFiles] = useState([]);
  const [dragging, setDragging] = useState(false);
  const [loading, setLoading] = useState(false);
  const [result, setResult] = useState(null);
  const inputRef = useRef(null);

  const addFiles = (incoming) => {
    const csvs = Array.from(incoming).filter((f) => f.name.endsWith(".csv"));
    setFiles((prev) => {
      const names = new Set(prev.map((f) => f.name));
      return [...prev, ...csvs.filter((f) => !names.has(f.name))];
    });
    setResult(null);
  };

  const removeFile = (name) => setFiles((prev) => prev.filter((f) => f.name !== name));

  const handleDrop = (e) => {
    e.preventDefault();
    setDragging(false);
    addFiles(e.dataTransfer.files);
  };

  const handleUpload = async () => {
    if (files.length === 0) return;
    setLoading(true);
    setResult(null);
    try {
      const formData = new FormData();
      files.forEach((f) => formData.append(guessField(f.name), f));

      const response = await fetch("http://127.0.0.1:5000/upload", {
        method: "POST",
        body: formData,
      });
      const data = await response.json();
      setResult({ ok: response.ok, message: data.message || JSON.stringify(data) });
      if (response.ok) setFiles([]);
    } catch {
      setResult({ ok: false, message: "Could not reach the server. Is Flask running?" });
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="card">
      <div className="section-heading">
        <div>
          <h2>Upload Business Data</h2>
          <p>Drop your CSV files here — branches, sales, employees, and more.</p>
        </div>
        {files.length > 0 && (
          <span className="pill">{files.length} file{files.length !== 1 ? "s" : ""} ready</span>
        )}
      </div>

      {/* Drop zone */}
      <div
        onClick={() => inputRef.current?.click()}
        onDragOver={(e) => { e.preventDefault(); setDragging(true); }}
        onDragLeave={() => setDragging(false)}
        onDrop={handleDrop}
        style={{
          border: `2px dashed ${dragging ? "#6366f1" : "#cbd5e1"}`,
          borderRadius: 14,
          padding: "36px 24px",
          textAlign: "center",
          cursor: "pointer",
          background: dragging ? "#eef2ff" : "#f8fafc",
          transition: "all 0.2s",
          marginBottom: 16,
        }}
      >
        <div style={{ fontSize: 32, marginBottom: 8 }}>📂</div>
        <div style={{ fontWeight: 600, color: "#334155", marginBottom: 4 }}>
          Click or drag CSV files here
        </div>
        <div style={{ fontSize: 13, color: "#94a3b8" }}>
          Supports multiple files at once
        </div>
        <input
          ref={inputRef}
          type="file"
          accept=".csv"
          multiple
          style={{ display: "none" }}
          onChange={(e) => addFiles(e.target.files)}
        />
      </div>

      {/* File list */}
      {files.length > 0 && (
        <div style={{ display: "flex", flexDirection: "column", gap: 8, marginBottom: 16 }}>
          {files.map((f) => (
            <div key={f.name} style={{
              display: "flex",
              alignItems: "center",
              justifyContent: "space-between",
              padding: "8px 14px",
              borderRadius: 10,
              background: "#ecfdf5",
              border: "1px solid #86efac",
            }}>
              <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
                <span style={{ fontSize: 16 }}>✓</span>
                <div>
                  <div style={{ fontWeight: 600, fontSize: 13, color: "#166534" }}>{f.name}</div>
                  <div style={{ fontSize: 11, color: "#4ade80" }}>→ {guessField(f.name)}</div>
                </div>
              </div>
              <button
                onClick={() => removeFile(f.name)}
                style={{
                  background: "none",
                  border: "none",
                  cursor: "pointer",
                  color: "#94a3b8",
                  fontSize: 18,
                  lineHeight: 1,
                  padding: "0 4px",
                }}
              >
                ×
              </button>
            </div>
          ))}
        </div>
      )}

      <button
        className="primary-btn"
        onClick={handleUpload}
        disabled={loading || files.length === 0}
        style={{ width: "100%" }}
      >
        {loading ? "Uploading…" : files.length > 0 ? `Upload ${files.length} File${files.length !== 1 ? "s" : ""}` : "Select files to upload"}
      </button>

      {result && (
        <div className={`result-box ${result.ok ? "success" : "error"}`}>
          <h3>{result.ok ? "Upload successful" : "Upload failed"}</h3>
          <p>{result.message}</p>
        </div>
      )}
    </div>
  );
}

export default UploadSection;
