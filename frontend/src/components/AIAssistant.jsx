import { useState, useEffect, useRef } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";

const CONTEXT_TYPES = [
  { key: "platform", label: "Platform Overview" },
  { key: "workforce", label: "Workforce Intelligence" },
  { key: "employee", label: "Employee" },
  { key: "schedule", label: "Weekly Schedule" },
  { key: "cycle", label: "Scheduling Cycle (alternatives)" },
  { key: "simulation", label: "Shift Simulation" },
];

const SUGGESTED_PROMPTS = [
  { text: "Explain this employee's Digital Twin", contextType: "employee" },
  { text: "Why is this employee considered high risk?", contextType: "employee" },
  { text: "Summarize this week's schedule", contextType: "schedule" },
  { text: "Compare the schedule alternatives in this cycle", contextType: "cycle" },
  { text: "Why is coverage lower than expected on this schedule?", contextType: "schedule" },
  { text: "Which employees require attention?", contextType: "workforce" },
  { text: "Summarize recent workforce performance", contextType: "workforce" },
  { text: "Explain this simulation's predicted outcome", contextType: "simulation" },
];

function modeLabel(mode) {
  return mode === "cloud" ? "Ollama Cloud" : mode === "local" ? "Local Ollama" : "Ollama";
}

function StatusBadge({ status }) {
  if (status === null) return <span className="status-badge status-on-leave">Checking…</span>;
  if (status.ok) return <span className="status-badge status-active">● {modeLabel(status.mode)} online ({status.model})</span>;
  return <span className="status-badge status-inactive">● {modeLabel(status?.mode)} offline</span>;
}

export default function AIAssistant({ onClose }) {
  const [status, setStatus] = useState(null);
  const [options, setOptions] = useState({ employees: [], cycles: [], schedules: [], simulations: [] });
  const [contextType, setContextType] = useState("platform");
  const [contextId, setContextId] = useState("");
  const [messages, setMessages] = useState([]);
  const [input, setInput] = useState("");
  const [loading, setLoading] = useState(false);
  const textareaRef = useRef(null);
  const scrollRef = useRef(null);

  useEffect(() => {
    fetch("/ai-assistant/status").then((r) => r.json()).then(setStatus).catch(() => setStatus({ ok: false, reason: "Could not reach the backend" }));
    fetch("/ai-assistant/context-options").then((r) => r.json()).then((data) => {
      if (!data.error) setOptions(data);
    }).catch(() => {});
  }, []);

  useEffect(() => {
    if (scrollRef.current) scrollRef.current.scrollTop = scrollRef.current.scrollHeight;
  }, [messages, loading]);

  const contextIdRequired = ["employee", "schedule", "cycle", "simulation"].includes(contextType);
  const contextIdOptions = {
    employee: options.employees.map((e) => ({ value: e.employee_id, label: `${e.full_name} (#${e.employee_id})` })),
    schedule: options.schedules.map((s) => ({ value: s.schedule_id, label: `${s.label || s.schedule_id} (${s.branch_city || "—"})` })),
    cycle: options.cycles.map((c) => ({ value: c.scheduling_cycle_id, label: `${c.scheduling_cycle_id} — ${c.branch_city || "—"} (${c.week_start || "—"})` })),
    simulation: options.simulations.map((s) => ({ value: s.simulation_id, label: `${s.simulation_id} (${s.status})` })),
  }[contextType] || [];

  function handleContextTypeChange(nextType) {
    setContextType(nextType);
    setContextId("");
  }

  function applySuggestedPrompt(prompt) {
    setContextType(prompt.contextType);
    setContextId("");
    setInput(prompt.text);
    textareaRef.current?.focus();
  }

  async function handleSend() {
    const question = input.trim();
    if (!question || loading) return;
    if (contextIdRequired && !contextId) {
      setMessages((prev) => [...prev, { role: "user", content: question }, {
        role: "assistant", isError: true,
        content: `Please select a ${contextType} above before asking a question grounded in it.`,
      }]);
      setInput("");
      return;
    }

    const conversationHistory = messages
      .filter((m) => !m.isError)
      .map((m) => ({ role: m.role, content: m.content }));

    setMessages((prev) => [...prev, { role: "user", content: question }]);
    setInput("");
    setLoading(true);

    try {
      const res = await fetch("/ai-assistant/ask", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          question, context_type: contextType, context_id: contextId || null,
          conversation_history: conversationHistory,
        }),
      });
      const data = await res.json();
      if (!data.ok) {
        setMessages((prev) => [...prev, {
          role: "assistant", isError: true,
          content: data.reason || "The AI model is unavailable right now.",
        }]);
      } else {
        setMessages((prev) => [...prev, {
          role: "assistant", content: data.answer, model: data.model, mode: data.mode,
          fallbackUsed: data.fallback_used, latencyMs: data.latency_ms,
        }]);
      }
    } catch {
      setMessages((prev) => [...prev, { role: "assistant", isError: true, content: "Could not reach the Sunday backend." }]);
    } finally {
      setLoading(false);
    }
  }

  function handleKeyDown(e) {
    if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) {
      e.preventDefault();
      handleSend();
    }
  }

  return (
    <div className="modal-overlay" onClick={onClose}>
      <div className="modal-panel modal-panel-wide" onClick={(e) => e.stopPropagation()}>
        <div className="section-heading">
          <div>
            <span className="ask-eyebrow">Ollama</span>
            <h2>AI Assistant</h2>
            <p>Ask about real Digital Twins, schedules, simulations, and workforce data — answered by Ollama, {status?.mode === "local" ? "running locally on this machine" : "via Ollama Cloud or a local fallback"}.</p>
          </div>
          <button className="modal-close" onClick={onClose} title="Close" style={{ position: "static", flexShrink: 0 }}>✕</button>
        </div>

        <div className="result-box info" style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 12, flexWrap: "wrap" }}>
          <span>
            <StatusBadge status={status} /> —{" "}
            {status?.mode === "local"
              ? "responses are generated entirely on this machine, never sent to a cloud AI provider."
              : "in Cloud mode, the business context used to answer your question (e.g. employee scores, schedules) is sent to Ollama Cloud for processing. Set OLLAMA_MODE=local to keep everything on this machine."}
          </span>
        </div>

        {status && !status.ok && (
          <div className="result-box error">
            {modeLabel(status.mode)} unavailable: {status.reason}. The rest of Sunday remains fully usable — try "Ask Sunday" in
            the sidebar for cloud-backed answers, or check the Ollama configuration and refresh this page.
          </div>
        )}

        <div className="wizard-actions" style={{ justifyContent: "flex-start", gap: 12, flexWrap: "wrap", marginTop: 12 }}>
          <label style={{ display: "flex", flexDirection: "column", gap: 4, fontSize: 13 }}>
            Context
            <select value={contextType} onChange={(e) => handleContextTypeChange(e.target.value)}>
              {CONTEXT_TYPES.map((c) => <option key={c.key} value={c.key}>{c.label}</option>)}
            </select>
          </label>
          {contextIdRequired && (
            <label style={{ display: "flex", flexDirection: "column", gap: 4, fontSize: 13 }}>
              Select {contextType}
              <select value={contextId} onChange={(e) => setContextId(e.target.value)}>
                <option value="">— choose —</option>
                {contextIdOptions.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
              </select>
            </label>
          )}
        </div>

        <p className="dash-panel-title" style={{ marginTop: 16 }}>Suggested Questions</p>
        <div className="examples" style={{ marginBottom: 16 }}>
          {SUGGESTED_PROMPTS.map((p) => (
            <button key={p.text} onClick={() => applySuggestedPrompt(p)}>{p.text}</button>
          ))}
        </div>

        <div className="ai-chat-scroll" ref={scrollRef}>
          {messages.length === 0 ? (
            <div className="dash-no-data">Ask a question above to start a conversation grounded in real Sunday data.</div>
          ) : (
            messages.map((m, i) => (
              <div key={i} className={`ai-chat-row ai-chat-${m.role}`}>
                <div className={`ai-chat-bubble ${m.isError ? "ai-chat-bubble-error" : ""}`}>
                  {m.role === "assistant" ? (
                    <ReactMarkdown remarkPlugins={[remarkGfm]}>{String(m.content || "")}</ReactMarkdown>
                  ) : (
                    <p style={{ margin: 0 }}>{m.content}</p>
                  )}
                  {m.model && (
                    <div className="ai-chat-meta">
                      via {modeLabel(m.mode)} ({m.model}){m.fallbackUsed ? " · cloud fallback to local" : ""}
                      {m.latencyMs != null ? ` · ${(m.latencyMs / 1000).toFixed(1)}s` : ""}
                    </div>
                  )}
                </div>
              </div>
            ))
          )}
          {loading && (
            <div className="ai-chat-row ai-chat-assistant">
              <div className="ai-chat-bubble">
                <span className="loading-dots"><span /><span /><span /></span>
              </div>
            </div>
          )}
        </div>

        <div className="textarea-wrapper" style={{ marginTop: 12 }}>
          <textarea
            ref={textareaRef}
            value={input}
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={handleKeyDown}
            placeholder="Ask about this employee, schedule, simulation, or the platform overall..."
          />
          <span className="char-count">{input.length > 0 ? `${input.length} chars` : ""}</span>
        </div>
        <button className="primary-btn ask-btn" onClick={handleSend} disabled={loading || !input.trim()}>
          {loading ? <span className="loading-dots"><span /><span /><span /></span> : "✦ Ask AI"}
        </button>
      </div>
    </div>
  );
}
