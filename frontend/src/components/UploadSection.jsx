import { useState } from 'react'

const FILE_FIELDS = [
  { key: 'employees', label: 'Employees CSV' },
  { key: 'products', label: 'Products CSV' },
  { key: 'work_schedule', label: 'Work Schedule CSV' },
  { key: 'shift_requests', label: 'Shift Requests CSV' },
  { key: 'daily_sales_cash', label: 'Daily Sales & Cash CSV' },
]

export default function UploadSection() {
  const [status, setStatus] = useState('')
  const [loading, setLoading] = useState(false)

  async function handleSubmit(e) {
    e.preventDefault()
    setLoading(true)
    setStatus('')

    const formData = new FormData(e.target)

    try {
      const res = await fetch('/upload', { method: 'POST', body: formData })
      const data = await res.json()
      setStatus(data.message)
    } catch {
      setStatus('Upload failed. Make sure the server is running.')
    } finally {
      setLoading(false)
    }
  }

  return (
    <section className="card">
      <h2>Upload Business Data</h2>
      <form onSubmit={handleSubmit}>
        {FILE_FIELDS.map(({ key, label }) => (
          <div key={key}>
            <label>{label}</label>
            <input type="file" name={key} accept=".csv" />
          </div>
        ))}
        <button type="submit" disabled={loading}>
          {loading ? 'Uploading...' : 'Upload Files'}
        </button>
      </form>
      {status && <p>{status}</p>}
    </section>
  )
}
