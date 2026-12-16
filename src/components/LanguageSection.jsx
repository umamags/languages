import { useEffect, useState } from 'react'
import CharacterMatrix from './CharacterMatrix'
import SentenceSection from './SentenceSection'
import malayalamData from '../data/malayalam'
import kannadaData from '../data/kannada'
import teluguData from '../data/telugu'
import tamilData from '../data/tamil'
import './LanguageSection.css'

const languageData = {
  malayalam: malayalamData,
  kannada: kannadaData,
  telugu: teluguData,
  tamil: tamilData,
}

export default function LanguageSection({ languageId }) {
  const [data, setData] = useState(null)
  const [loading, setLoading] = useState(true)
  const [activeSection, setActiveSection] = useState('a')

  useEffect(() => {
    setLoading(true)
    const selectedData = languageData[languageId]
    if (selectedData) {
      setData(selectedData)
      setLoading(false)
    } else {
      setLoading(false)
    }
  }, [languageId])

  if (loading) {
    return <div className="loading">Loading language data...</div>
  }

  if (!data) {
    return <div className="error">Failed to load language data</div>
  }

  const sections = [
    { id: 'a', label: 'Section A: Alphabet & Vowels' },
    { id: 'b', label: 'Section B: Common Phrases' },
  ]

  return (
    <div className="language-section">
      <div className="section-tabs" role="tablist">
        {sections.map((section) => (
          <button
            key={section.id}
            role="tab"
            id={`${languageId}-tab-${section.id}`}
            aria-selected={activeSection === section.id}
            aria-controls={`${languageId}-panel-${section.id}`}
            className={`section-tab ${activeSection === section.id ? 'active' : ''}`}
            onClick={() => setActiveSection(section.id)}
          >
            {section.label}
          </button>
        ))}
      </div>

      {activeSection === 'a' && (
        <section
          className="section-a"
          role="tabpanel"
          id={`${languageId}-panel-a`}
          aria-labelledby={`${languageId}-tab-a`}
        >
          <h2>Section A: Alphabet & Vowels</h2>
          <CharacterMatrix
            consonants={data.consonants}
            vowels={data.vowels}
            languageName={data.name}
          />
        </section>
      )}

      {activeSection === 'b' && (
        <section
          className="section-b"
          role="tabpanel"
          id={`${languageId}-panel-b`}
          aria-labelledby={`${languageId}-tab-b`}
        >
          <h2>Section B: Common Phrases</h2>
          <SentenceSection
            sentences={data.sentences}
            languageId={languageId}
          />
        </section>
      )}
    </div>
  )
}
