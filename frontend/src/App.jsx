import { useState } from 'react'
import { parseWhatsAppChat } from './parseWhatsAppChat.js'

const PAGE_SIZE = 50
const formatCount = new Intl.NumberFormat().format

function App() {
  const [chat, setChat] = useState(null)
  const [error, setError] = useState('')
  const [isReading, setIsReading] = useState(false)
  const [page, setPage] = useState(0)

  async function importChat(event) {
    const input = event.currentTarget
    const file = input.files[0]
    if (!file) return

    input.value = ''
    setError('')

    if (!file.name.toLowerCase().endsWith('.txt')) {
      setError('Choose a WhatsApp .txt export. If you have a ZIP file, extract the .txt file first.')
      return
    }

    setIsReading(true)
    try {
      const messages = parseWhatsAppChat(await file.text())
      if (!messages.length) {
        setError('No messages found. Choose a WhatsApp .txt export that contains chat messages.')
        return
      }

      setChat({ name: file.name, messages })
      setPage(0)
    } catch {
      setError('This file could not be read. Try selecting it again.')
    } finally {
      setIsReading(false)
    }
  }

  function clearChat() {
    setChat(null)
    setError('')
  }

  const messageCount = chat?.messages.length ?? 0
  const firstMessage = page * PAGE_SIZE
  const lastMessage = Math.min(firstMessage + PAGE_SIZE, messageCount)

  return (
    <main className="workspace">
      <header className="intro">
        <h1>ChatLens</h1>
        <p>Import a WhatsApp chat to preview your messages.</p>
      </header>

      <section className="panel import-panel" aria-labelledby="import-title">
        <h2 id="import-title">Import a chat</h2>
        <p id="import-help">Choose the .txt file from your WhatsApp export. Your messages stay in this browser tab.</p>
        <label htmlFor="chat-file">WhatsApp chat export</label>
        <input
          id="chat-file"
          type="file"
          accept=".txt,text/plain"
          aria-describedby="import-help"
          onChange={importChat}
          disabled={isReading}
        />
        <p className="status" role="status">
          {isReading && 'Reading your chat…'}
          {!isReading && chat && `${formatCount(messageCount)} messages imported from ${chat.name}.`}
        </p>
        {error && <p className="error" role="alert">{error}</p>}
      </section>

      {chat && (
        <section className="panel preview" aria-labelledby="preview-title">
          <div className="preview-heading">
            <h2 id="preview-title">Message preview</h2>
            <button type="button" onClick={clearChat} disabled={isReading}>
              Clear chat
            </button>
          </div>
          {messageCount > PAGE_SIZE && (
            <nav className="pagination" aria-label="Message preview pages">
              <p aria-live="polite">{formatCount(firstMessage + 1)}–{formatCount(lastMessage)} of {formatCount(messageCount)}</p>
              <div className="page-buttons">
                <button type="button" disabled={page === 0} onClick={() => setPage(page - 1)}>Previous</button>
                <button type="button" disabled={lastMessage === messageCount} onClick={() => setPage(page + 1)}>Next</button>
              </div>
            </nav>
          )}
          <ul className="messages">
            {chat.messages.slice(firstMessage, lastMessage).map((message) => (
              <li key={message.id}>
                <div className="message-heading">
                  <strong dir="auto">{message.sender}</strong>
                  <span>{message.date} · {message.time}</span>
                </div>
                <p className="message-text" dir="auto">{message.text}</p>
              </li>
            ))}
          </ul>
        </section>
      )}
    </main>
  )
}

export default App
