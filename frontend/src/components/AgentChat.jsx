import { useEffect, useRef, useState } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import EmployeeCard from "./EmployeeCard";
import ScheduleComparisonCards from "./ScheduleComparisonCards";

const MARKDOWN_COMPONENTS = {
  table: ({ children }) => <div className="ai-chat-bubble-table-wrap"><table>{children}</table></div>,
};

const SESSION_STORAGE_KEY = "sunday_agent_session_id";

// Every one of these was individually run against the live agent (real
// Ollama Cloud + real DynamoDB data) and verified to return a grounded,
// non-generic answer -- see docs/ (final report) for the full pass/fail
// table. Two originally-planned suggestions ("Explain schedule
// alternative A", "Compare Optimal Balanced and Financial Balanced") were
// dropped: both require a specific schedule/cycle id that only exists
// once a schedule has actually been generated in this conversation, so
// they can never work as a cold-start suggestion -- they're genuinely
// good follow-up questions, just not standalone ones.
const SUGGESTED_PROMPTS = [
  { icon: "◐", text: "Tell me about employee 101" },
  { icon: "⇄", text: "Compare employee 101 and employee 104" },
  { icon: "☾", text: "Which employees prefer the evening shift?" },
  { icon: "▲", text: "Which employees have low confidence Digital Twins?" },
  { icon: "◈", text: "Show me the best employee pairs by chemistry" },
  { icon: "⚠", text: "What are the workforce risks for this week?" },
];

const MORE_SUGGESTIONS = [
  "Which employees have the highest overall Twin score?",
  "Who has the lowest reliability score in Tel Aviv?",
  "Which employees in Jerusalem have a reliability score below 70?",
  "Which shift managers have the highest sales readiness?",
  "What are the main workforce risks next week?",
  "What is the branch summary for Tel Aviv?",
];

const EXPLORE_CARDS = [
  { key: "digitalTwins", icon: "❖", title: "Digital Twins", desc: "Explore employee strengths, scores and operational readiness." },
  { key: "workforce", icon: "◉", title: "Workforce Overview", desc: "See key workforce metrics and trends at a glance." },
  { key: "planning", icon: "▤", title: "Weekly Planning", desc: "Generate and compare schedule alternatives." },
  { key: "chemistry", icon: "◈", title: "Employee Chemistry", desc: "Discover how employees perform together." },
];

// Cycled as an ambient "the agent is working" indicator while waiting for
// the (single, blocking) /ai-agent/chat response -- honestly framed as
// generic possible activity, not a claim of real-time step-by-step
// progress the backend doesn't stream today. The REAL, confirmed tools
// used are shown afterward from tool_calls_made, once the response lands.
const AMBIENT_ACTIVITIES = [
  "Reading Digital Twins…", "Comparing employees…", "Reading Employee Chemistry…",
  "Generating schedules…", "Running simulations…",
];

function modeLabel(mode) {
  return mode === "cloud" ? "Ollama Cloud" : mode === "local" ? "Local Ollama" : "Ollama";
}

function getSessionId() {
  let id = sessionStorage.getItem(SESSION_STORAGE_KEY);
  if (!id) {
    id = (crypto.randomUUID ? crypto.randomUUID() : `sess-${Date.now()}-${Math.random().toString(16).slice(2)}`);
    sessionStorage.setItem(SESSION_STORAGE_KEY, id);
  }
  return id;
}

function shuffled(arr) {
  return [...arr].sort(() => Math.random() - 0.5);
}

function AmbientActivity() {
  const [index, setIndex] = useState(0);
  useEffect(() => {
    const timer = setInterval(() => setIndex((i) => (i + 1) % AMBIENT_ACTIVITIES.length), 1100);
    return () => clearInterval(timer);
  }, []);
  return (
    <div className="ai-chat-row ai-chat-assistant">
      <div className="ai-chat-bubble">
        <span className="agent-activity-chip agent-activity-chip-pending">
          <span className="loading-dots"><span /><span /><span /></span>
          {AMBIENT_ACTIVITIES[index]}
        </span>
      </div>
    </div>
  );
}

function flattenEmployee(entry) {
  // GetEmployee/CompareEmployees return {employee, digital_twin} pairs --
  // EmployeeCard expects the flat shape GET /employees already returns
  // elsewhere in the app, so merge them the same way.
  if (!entry?.employee) return null;
  return { ...entry.employee, ...(entry.digital_twin || {}) };
}

function ToolResultCards({ toolCalls }) {
  if (!toolCalls || toolCalls.length === 0) return null;

  return (
    <>
      {toolCalls.map((call, i) => {
        if (!call.result) return null;

        if (call.tool_name === "GetEmployee") {
          const employee = flattenEmployee(call.result);
          if (!employee) return null;
          return (
            <div key={i} className="agent-result-cards agent-result-cards-single">
              <EmployeeCard employee={employee} />
            </div>
          );
        }

        if (call.tool_name === "CompareEmployees" && Array.isArray(call.result.employees)) {
          const employees = call.result.employees.map(flattenEmployee).filter(Boolean);
          if (employees.length === 0) return null;
          return (
            <div key={i} className="agent-result-cards">
              {employees.map((e) => <EmployeeCard key={e.employee_id} employee={e} />)}
            </div>
          );
        }

        if (call.tool_name === "GenerateSchedule" && Array.isArray(call.result.schedules)) {
          return (
            <div key={i} className="agent-result-schedule-cards">
              <ScheduleComparisonCards schedules={call.result.schedules} />
            </div>
          );
        }

        if (call.tool_name === "CompareAlternatives" && call.result.schedule_a && call.result.schedule_b) {
          return (
            <div key={i} className="agent-result-schedule-cards">
              <ScheduleComparisonCards schedules={[call.result.schedule_a, call.result.schedule_b]} />
            </div>
          );
        }

        return null;
      })}
    </>
  );
}

function ToolActivityRow({ toolCalls }) {
  if (!toolCalls || toolCalls.length === 0) return null;
  const labels = [...new Set(toolCalls.map((t) => t.activity_label).filter(Boolean))];
  if (labels.length === 0) return null;
  return (
    <div className="agent-activity-row">
      {labels.map((label) => (
        <span key={label} className="agent-activity-chip agent-activity-chip-done">✓ {label}</span>
      ))}
    </div>
  );
}

/**
 * The Sunday AI Assistant's primary experience -- a LangGraph agent that
 * plans, calls real backend tools, and explains, not a single-shot prompt.
 * Session context (branch/week/planning identifiers) is carried server-side
 * in AgentSessions, so this component only needs to send the question and
 * a session_id -- no manual "context type" picker.
 */
export default function AgentChat({ branchId, selectedWeek, onNavigate }) {
  const [messages, setMessages] = useState([]);
  const [input, setInput] = useState("");
  const [loading, setLoading] = useState(false);
  const [lastActivity, setLastActivity] = useState([]);
  const [suggestions, setSuggestions] = useState(() => shuffled(MORE_SUGGESTIONS).slice(0, 4));
  const sessionIdRef = useRef(getSessionId());
  const scrollRef = useRef(null);
  const textareaRef = useRef(null);

  useEffect(() => {
    if (scrollRef.current) scrollRef.current.scrollTop = scrollRef.current.scrollHeight;
  }, [messages, loading]);

  async function handleSend(question) {
    const trimmed = (question ?? input).trim();
    if (!trimmed || loading) return;

    setMessages((prev) => [...prev, { role: "user", content: trimmed }]);
    setInput("");
    setLoading(true);

    try {
      const res = await fetch("/ai-agent/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          question: trimmed, session_id: sessionIdRef.current,
          branch_id: branchId ?? null, selected_week: selectedWeek ?? null,
        }),
      });
      const data = await res.json();
      if (data.error) {
        setMessages((prev) => [...prev, { role: "assistant", isError: true, content: data.error }]);
      } else if (data.blocked) {
        setMessages((prev) => [...prev, { role: "assistant", isError: true, content: data.answer }]);
      } else {
        setMessages((prev) => [...prev, {
          role: "assistant", content: data.answer, model: data.model, mode: data.mode,
          confidence: data.confidence, toolCalls: data.tool_calls_made, traceUrl: data.trace_url,
        }]);
        setLastActivity(data.tool_calls_made ?? []);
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

  const activityLabels = [...new Set((lastActivity ?? []).map((t) => t.activity_label).filter(Boolean))];

  return (
    <div className="agent-page">
      <div className="agent-main-col">
        <div className="agent-shell-header">
          <div className="agent-shell-icon">✦</div>
          <div>
            <h1>Hi! I'm Sunday AI Assistant</h1>
            <p>Ask me anything about your workforce, employees, schedules and planning.</p>
          </div>
        </div>

        <div className="agent-suggestions">
          {SUGGESTED_PROMPTS.map((p) => (
            <button key={p.text} onClick={() => handleSend(p.text)}>
              <span className="agent-suggestion-icon">{p.icon}</span>
              {p.text}
            </button>
          ))}
        </div>

        <div className="agent-chat-panel">
          <div className="ai-chat-scroll agent-chat-scroll" ref={scrollRef}>
            {messages.length === 0 ? (
              <div className="agent-empty-state">
                <div className="agent-empty-icon">💬</div>
                <h3>Start a conversation</h3>
                <p>Ask a question above or type your own message.</p>
                <p className="agent-empty-sub">The assistant will analyze live data from Digital Twins, Employee Chemistry and the Planning Engine.</p>
              </div>
            ) : (
              messages.map((m, i) => (
                <div key={i}>
                  <div className={`ai-chat-row ai-chat-${m.role}`}>
                    <div className={`ai-chat-bubble ${m.isError ? "ai-chat-bubble-error" : ""}`}>
                      {m.role === "assistant" ? (
                        <ReactMarkdown remarkPlugins={[remarkGfm]} components={MARKDOWN_COMPONENTS}>{String(m.content || "")}</ReactMarkdown>
                      ) : (
                        <p style={{ margin: 0 }}>{m.content}</p>
                      )}
                      {m.model && (
                        <div className="ai-chat-meta">
                          via {modeLabel(m.mode)} ({m.model})
                          {m.confidence && m.confidence !== "high" ? ` · ${m.confidence} confidence` : ""}
                          {m.traceUrl && (
                            <>
                              {" · "}
                              <a href={m.traceUrl} target="_blank" rel="noopener noreferrer" className="ai-chat-trace-link">
                                View trace ↗
                              </a>
                            </>
                          )}
                        </div>
                      )}
                    </div>
                  </div>
                  {m.role === "assistant" && <ToolResultCards toolCalls={m.toolCalls} />}
                  {m.role === "assistant" && <ToolActivityRow toolCalls={m.toolCalls} />}
                </div>
              ))
            )}
            {loading && <AmbientActivity />}
          </div>

          <div className="agent-input-bar">
            <div className="textarea-wrapper">
              <textarea
                ref={textareaRef}
                value={input}
                onChange={(e) => setInput(e.target.value)}
                onKeyDown={handleKeyDown}
                placeholder="Ask anything about your workforce…"
              />
            </div>
            <button className="primary-btn ask-btn" onClick={() => handleSend()} disabled={loading || !input.trim()}>
              {loading ? <span className="loading-dots"><span /><span /><span /></span> : "➤ Send"}
            </button>
          </div>
          <p className="agent-disclaimer">AI can make mistakes. Always review important planning decisions.</p>
        </div>

        <p className="page-header-eyebrow">Explore Key Areas</p>
        <div className="explore-grid">
          {EXPLORE_CARDS.map((c) => (
            <div key={c.key} className="explore-card">
              <div className="explore-card-icon">{c.icon}</div>
              <h4>{c.title}</h4>
              <p>{c.desc}</p>
              <button type="button" className="secondary-btn" onClick={() => onNavigate?.(c.key)}>Open</button>
            </div>
          ))}
        </div>
      </div>

      <aside className="agent-right-col">
        <div className="agent-side-card">
          <h4>Context</h4>
          <div className="agent-context-row"><span>Branch</span><strong>{branchId ? `#${branchId}` : "All branches"}</strong></div>
          <div className="agent-context-row"><span>Week</span><strong>{selectedWeek ?? "Current"}</strong></div>
          <div className="agent-context-row"><span>Status</span><strong className="tone-good-text">● Live data from DynamoDB</strong></div>
        </div>

        <div className="agent-side-card">
          <h4>Agent Activity</h4>
          {activityLabels.length === 0 ? (
            <div className="agent-activity-empty">
              <p>No activity yet</p>
              <span>Ask a question to see the agent's actions here.</span>
            </div>
          ) : (
            <div className="agent-activity-list">
              {activityLabels.map((label) => (
                <div key={label} className="agent-activity-list-row">✓ {label}</div>
              ))}
            </div>
          )}
        </div>

        <div className="agent-side-card">
          <h4>Suggested Questions</h4>
          <div className="agent-side-suggestions">
            {suggestions.map((s) => (
              <button key={s} onClick={() => handleSend(s)}>{s}</button>
            ))}
          </div>
          <button type="button" className="secondary-btn" style={{ width: "100%", marginTop: 10 }} onClick={() => setSuggestions(shuffled(MORE_SUGGESTIONS).slice(0, 4))}>
            ⟳ Refresh Suggestions
          </button>
        </div>
      </aside>
    </div>
  );
}
