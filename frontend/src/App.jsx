import { useState } from 'react'
import UploadSection from './components/UploadSection'
import AskSection from './components/AskSection'
import './App.css'

function App() {
  return (
    <div className="container">
      <header>
        <h1>SalesInsight AI</h1>
        <p>AI-powered sales, workforce and shift analytics system.</p>
      </header>
      <UploadSection />
      <AskSection />
    </div>
  )
}

export default App
