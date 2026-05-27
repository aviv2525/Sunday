import { useState } from 'react'

const EXAMPLE_QUESTIONS = [
  'Who should I schedule on Wednesday?',
  'Which employees work best together?',
  'Was there any cash shortage this week?',
  'Who had the best sales performance?',
]

export default function AskSection() {
  const [question, setQuestion] = useState('')
  const [answer, setAnswer] = useState('')
  const [loading, setLoading] = useState(false)

  async function handleAsk() {
    if (!question.trim()) return
    setLoading(true)
    setAnswer('')

    try {
      const res = await fetch('/ask', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ question }),
      })
      const data = await res.json()
      setAnswer(data.answer)
    } catch {
      setAnswer('Error connecting to server.')
    } finally {
      setLoading(false)
    }
  }

  return (
    <section className="card">
      <h2>Ask SalesInsight AI</h2>

      <div className="examples">
        {EXAMPLE_QUESTIONS.map((q) => (
          <button key={q} onClick={() => setQuestion(q)}>
            {q}
          </button>
        ))}
      </div>

      <textarea
        value={question}
        onChange={(e) => setQuestion(e.target.value)}
        placeholder="Ask a question about your business data..."
      />
      <button onClick={handleAsk} disabled={loading}>
        {loading ? 'Analyzing...' : 'Ask'}
      </button>

      {answer && (
        <div id="answerBox">
          <h3>AI Response</h3>
          <p>{answer}</p>
        </div>
      )}
    </section>
  )
}
