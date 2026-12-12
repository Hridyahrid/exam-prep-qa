import { useEffect, useRef, useState } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import "./App.css";

const API = "http://localhost:8000";

const QUICK = [
  "Make a 5-day study to-do list for my exam",
  "Which topics repeat most?",
  "Which Module 3 questions repeat most?",
  "Show past questions from Module 2",
  "What topics are in Module 1 of the syllabus?",
  "Give me viva questions on Module 4",
];

function showSources(sources) {
  const names = sources.map((s) => (s.page === "-" ? s.source : `${s.source} p.${s.page}`));
  return [...new Set(names)].join(" · ");
}

// Renders Markdown with interactive clickable checkboxes + progress tracker
function InteractiveMarkdown({ text, msgId }) {
  const storageKey = `study-todo-${msgId}`;
  const [checked, setChecked] = useState(() => {
    try {
      return JSON.parse(localStorage.getItem(storageKey)) || {};
    } catch {
      return {};
    }
  });

  // Extract all "- [ ] task" lines so we can track progress and toggle them
  const lines = text.split("\n");
  const tasks = [];
  lines.forEach((line, idx) => {
    const match = line.match(/^\s*[-*]\s+\[([ xX])\]\s+(.*)$/);
    if (match) {
      tasks.push({ idx, label: match[2] });
    }
  });

  function toggleTask(idx) {
    setChecked((prev) => {
      const next = { ...prev, [idx]: !prev[idx] };
      localStorage.setItem(storageKey, JSON.stringify(next));
      return next;
    });
  }

  // If this message contains no checkboxes, render standard Markdown
  if (tasks.length === 0) {
    return (
      <div className="md">
        <ReactMarkdown remarkPlugins={[remarkGfm]}>{text}</ReactMarkdown>
      </div>
    );
  }

  const completedCount = tasks.filter((t) => checked[t.idx]).length;
  const pct = Math.round((completedCount / tasks.length) * 100);

  // Split text into blocks so non-task Markdown renders normally and task lines render as interactive checklists
  const blocks = [];
  let mdBuffer = [];
  let taskBuffer = [];

  function flushMd() {
    if (mdBuffer.length > 0) {
      blocks.push({ type: "md", content: mdBuffer.join("\n") });
      mdBuffer = [];
    }
  }

  function flushTasks() {
    if (taskBuffer.length > 0) {
      blocks.push({ type: "tasks", items: taskBuffer });
      taskBuffer = [];
    }
  }

  lines.forEach((line, idx) => {
    const match = line.match(/^\s*[-*]\s+\[([ xX])\]\s+(.*)$/);
    if (match) {
      flushMd();
      taskBuffer.push({ idx, label: match[2] });
    } else {
      flushTasks();
      mdBuffer.push(line);
    }
  });
  flushMd();
  flushTasks();

  return (
    <div className="md">
      <div className="todo-progress-card">
        <div className="todo-progress-top">
          <span>📋 Study Progress</span>
          <strong>
            {completedCount} / {tasks.length} completed ({pct}%)
          </strong>
        </div>
        <div className="todo-progress-bar">
          <div className="todo-progress-fill" style={{ width: `${pct}%` }} />
        </div>
      </div>

      {blocks.map((b, i) =>
        b.type === "md" ? (
          <ReactMarkdown key={i} remarkPlugins={[remarkGfm]}>
            {b.content}
          </ReactMarkdown>
        ) : (
          <ul key={i} className="todo-list">
            {b.items.map((item) => {
              const isDone = !!checked[item.idx];
              return (
                <li
                  key={item.idx}
                  className={`todo-item ${isDone ? "done" : ""}`}
                  onClick={() => toggleTask(item.idx)}
                >
                  <input
                    type="checkbox"
                    checked={isDone}
                    onChange={() => {}}
                  />
                  <span>{item.label}</span>
                </li>
              );
            })}
          </ul>
        )
      )}
    </div>
  );
}

function App() {
  const [question, setQuestion] = useState("");
  const [messages, setMessages] = useState([]);
  const [loading, setLoading] = useState(false);
  const [subjects, setSubjects] = useState([]);
  const [subject, setSubject] = useState("");
  const [category, setCategory] = useState("notes");
  const [uploading, setUploading] = useState(false);
  const chatEndRef = useRef(null);

  function loadSubjects() {
    fetch(`${API}/subjects`)
      .then((res) => res.json())
      .then((data) => setSubjects(data.subjects))
      .catch(() => {});
  }

  useEffect(() => {
    loadSubjects();
  }, []);

  useEffect(() => {
    chatEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, loading]);

  function addMessage(msg) {
    setMessages((old) => [...old, { id: Date.now() + Math.random(), ...msg }]);
  }

  async function handleFileUpload(e) {
    const file = e.target.files?.[0];
    if (!file) return;
    setUploading(true);
    const formData = new FormData();
    formData.append("file", file);
    formData.append("category", category);

    try {
      const res = await fetch(`${API}/upload`, {
        method: "POST",
        body: formData,
      });
      if (!res.ok) throw new Error("Upload error");
      const data = await res.json();
      loadSubjects();
      addMessage({
        role: "bot",
        text: `✅ **${data.message}**\n\nIndexed **${data.pieces}** text pieces and **${data.questions}** past questions. Ask a question from this file below!`,
      });
    } catch {
      addMessage({
        role: "bot",
        text: "❌ Upload failed. Check that the backend is running and `python-multipart` is installed.",
      });
    } finally {
      setUploading(false);
      e.target.value = "";
    }
  }

  async function askQuestion(text) {
    const myQuestion = (text ?? question).trim();
    if (!myQuestion) return;
    addMessage({ role: "user", text: myQuestion });
    setQuestion("");
    setLoading(true);
    try {
      const res = await fetch(`${API}/ask`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ question: myQuestion, subject: subject || null }),
      });
      if (!res.ok) throw new Error("Server error");
      const data = await res.json();
      addMessage({
        role: "bot",
        text: data.answer,
        sources: data.sources,
        route: data.route,
        model: data.model,
      });
    } catch {
      addMessage({ role: "bot", text: "Oops! Is the backend running on `http://localhost:8000`?" });
    }
    setLoading(false);
  }

  return (
    <div className="app">
      <header className="header-card">
        <div className="brand">
          <div className="brand-icon">📚</div>
          <div>
            <h1>Exam Prep Q&amp;A</h1>
            <p>Syllabus-grounded answers, past paper repeats &amp; study checklists</p>
          </div>
        </div>

        <div className="controls">
          <div className="control-group">
            <label htmlFor="subject-select">Subject</label>
            <select id="subject-select" value={subject} onChange={(e) => setSubject(e.target.value)}>
              <option value="">All subjects</option>
              {subjects.map((s) => (
                <option key={s} value={s}>{s}</option>
              ))}
            </select>
          </div>

          <div className="upload-group">
            <select value={category} onChange={(e) => setCategory(e.target.value)} disabled={uploading}>
              <option value="notes">Notes</option>
              <option value="syllabus">Syllabus</option>
              <option value="papers">Past Paper</option>
            </select>
            <label className={`upload-btn ${uploading ? "disabled" : ""}`}>
              {uploading ? "⏳ Indexing..." : "📎 Upload PDF"}
              <input type="file" accept=".pdf" onChange={handleFileUpload} disabled={uploading} hidden />
            </label>
          </div>
        </div>
      </header>

      <main className="chat">
        {messages.length === 0 && (
          <div className="hint">
            <div className="hint-title">What would you like to revise today?</div>
            <div className="hint-sub">
              Generate an interactive study to-do list, check repeated questions, or upload new PDFs.
            </div>
            <div className="chips">
              {QUICK.map((q) => (
                <button key={q} onClick={() => askQuestion(q)}>{q}</button>
              ))}
            </div>
          </div>
        )}

        {messages.map((m) => (
          <div key={m.id} className={`msg ${m.role}`}>
            {m.role === "bot" ? (
              <InteractiveMarkdown text={m.text} msgId={m.id} />
            ) : (
              <p>{m.text}</p>
            )}

            {(m.route || m.sources?.length > 0) && (
              <div className="meta-row">
                {m.route && <span className="badge">🧭 {m.route} · {m.model}</span>}
                {m.sources?.length > 0 && <span className="sources-tag">📄 {showSources(m.sources)}</span>}
              </div>
            )}
          </div>
        ))}

        {loading && (
          <div className="msg bot">
            <span className="thinking">🤔 Building your answer…</span>
          </div>
        )}
        <div ref={chatEndRef} />
      </main>

      <div className="ask-box">
        <input
          value={question}
          onChange={(e) => setQuestion(e.target.value)}
          onKeyDown={(e) => e.key === "Enter" && askQuestion()}
          placeholder="Ask about a topic, or type 'Make a 4-day study to-do list'..."
        />
        <button onClick={() => askQuestion()} disabled={loading || !question.trim()}>
          Ask
        </button>
      </div>
    </div>
  );
}

export default App;