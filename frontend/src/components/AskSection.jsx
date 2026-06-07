import { useState, useRef } from 'react'
import ReactMarkdown from "react-markdown"


const EXAMPLE_QUESTIONS = [
  'Who should I schedule on Wednesday in Tel Aviv Branch?',
  'Which employees work best together in the Tel Aviv Branch?',
  'Which employees is the strongest promotion candidate?',
  'Was there any cash shostrongest promotion candidate?',
  'Was there any cash shortage this week in the Tel Aviv Branch?',
  'Who had the best sales performance in the Ramat Gan Branch this month?',
  'Is employee X a strong candidate for promotion to branch manager in the Tel Aviv Branch?'
]

export default function AskSection() {
  const [question, setQuestion] = useState('')
  const [answer, setAnswer] = useState('')
  const [isError, setIsError] = useState(false)
  const [loading, setLoading] = useState(false)
  const [copied, setCopied] = useState(false)
  const textareaRef = useRef(null)

  async function handleAsk() {
    if (!question.trim()) return
    setLoading(true)
    setAnswer('')
    setIsError(false)

    try {
      const res = await fetch('/ask', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ question }),
      })

      const data = await res.json()

      if (!res.ok) {
        setIsError(true)
        setAnswer(data.error || 'Server error.')
        return
      }

      setAnswer(data.answer)
    } catch {
      setIsError(true)
      setAnswer('Error connecting to Flask server.')
    } finally {
      setLoading(false)
    }
  }

  function handleKeyDown(e) {
    if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) {
      e.preventDefault()
      handleAsk()
    }
  }

  function handleCopy() {
    navigator.clipboard.writeText(answer)
    setCopied(true)
    setTimeout(() => setCopied(false), 2000)
  }

  return (
    <section className="card ask-card">
      <div className="ask-header">
        <div>
          <span className="ask-eyebrow">AI Assistant</span>
          <h2>Ask SalesInsight AI</h2>
        </div>
        <span className="ask-hint">Ctrl + Enter to send</span>
      </div>

      <div className="examples">
        {EXAMPLE_QUESTIONS.map((q) => (
          <button key={q} onClick={() => { setQuestion(q); textareaRef.current?.focus() }}>
            {q}
          </button>
        ))}
      </div>

      <div className="textarea-wrapper">
        <textarea
          ref={textareaRef}
          value={question}
          onChange={(e) => setQuestion(e.target.value)}
          onKeyDown={handleKeyDown}
          placeholder="Ask a question about your business data..."
        />
        <span className="char-count">{question.length > 0 ? `${question.length} chars` : ''}</span>
      </div>

      <button
        className="primary-btn ask-btn"
        onClick={handleAsk}
        disabled={loading || !question.trim()}
      >
        {loading ? <span className="loading-dots"><span /><span /><span /></span> : '✦ Ask AI'}
      </button>

      {answer && (
        <div className={`answer-box ${isError ? 'answer-error' : ''}`}>
          <div className="answer-header">
            <div className={`ai-avatar ${isError ? 'ai-avatar-error' : ''}`}>
              {isError ? '!' : 'AI'}
            </div>
            <div style={{ flex: 1 }}>
              <h3>{isError ? 'Error' : 'SalesInsight AI'}</h3>
              <p>{isError ? 'Something went wrong' : 'Based on your uploaded data'}</p>
            </div>
            {!isError && (
              <button className="copy-btn" onClick={handleCopy}>
                {copied ? '✓ Copied' : 'Copy'}
              </button>
            )}
          </div>
          <div className="answer-text">
            <ReactMarkdown>{String(answer || '')}</ReactMarkdown>
          </div>
        </div>
      )}
    </section>
  )
}
