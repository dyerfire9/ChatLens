import { useRef, useState } from 'react'
import Landing, { SiteHeader } from './Landing.jsx'
import Analytics from './Analytics.jsx'
import { ChatDateError, parseWhatsAppChat } from './parseWhatsAppChat.js'

const PAGE_SIZE = 50
const MAX_FILE_BYTES = 10 * 1024 * 1024
const formatCount = new Intl.NumberFormat().format
const formatDate = new Intl.DateTimeFormat(undefined, { dateStyle: 'medium', timeZone: 'UTC' }).format

function validateFile(file) {
  const name = file.name.toLowerCase()
  if (name.endsWith('.zip')) return 'Unzip the export, then choose the .txt file inside.'
  if (!name.endsWith('.txt')) return 'Choose a .txt file exported from WhatsApp.'
  if (file.size === 0) return 'This file is empty. Export the chat again from WhatsApp.'
  if (file.size > MAX_FILE_BYTES) return 'This file is larger than 10 MB. Try a smaller export.'
  return ''
}

function App() {
  const [chat, setChat] = useState(null)
  const [error, setError] = useState('')
  const [pendingImport, setPendingImport] = useState(null)
  const [isReading, setIsReading] = useState(false)
  const [isDragging, setIsDragging] = useState(false)
  const [page, setPage] = useState(0)
  const reading = useRef(false)
  const importId = useRef(0)

  function finishImport(name, text, dateOrder) {
    setError('')
    setPendingImport(null)

    try {
      const messages = parseWhatsAppChat(text, dateOrder)
      if (!messages.length) {
        setError(text.trim()
          ? 'No WhatsApp messages were found. Open the conversation in WhatsApp, choose Export chat and Without media, then select the exported .txt file.'
          : 'This file is empty. Export the chat again from WhatsApp.')
        return
      }

      setChat({ name, messages, text, dateOrder, id: ++importId.current })
      setPage(0)
    } catch (failure) {
      if (failure instanceof ChatDateError && failure.exampleDate) {
        setPendingImport({ name, text, prompt: failure.message })
        return
      }
      setError(failure instanceof ChatDateError
        ? failure.message
        : 'ChatLens could not process this export. Try exporting the chat again.')
    }
  }

  async function importFiles(files) {
    if (reading.current || !files.length) return

    setError('')
    setPendingImport(null)
    if (files.length > 1) {
      setError('Choose one WhatsApp chat export at a time.')
      return
    }

    const file = files[0]
    const validationError = validateFile(file)
    if (validationError) {
      setError(validationError)
      return
    }

    reading.current = true
    setIsReading(true)
    try {
      finishImport(file.name, await file.text(), 'AUTO')
    } catch {
      setError('ChatLens could not read this file. Check that it is stored on your device, then try again.')
    } finally {
      reading.current = false
      setIsReading(false)
    }
  }

  function chooseFile(event) {
    const input = event.currentTarget
    const files = Array.from(input.files)
    input.value = ''
    void importFiles(files)
  }

  function dragFile(event) {
    if (!event.dataTransfer.types.includes('Files')) return
    event.preventDefault()
    event.dataTransfer.dropEffect = reading.current ? 'none' : 'copy'
    setIsDragging(!reading.current)
  }

  function dropFile(event) {
    event.preventDefault()
    setIsDragging(false)
    void importFiles(event.dataTransfer.files)
  }

  function clearChat() {
    setChat(null)
    setPendingImport(null)
    setError('')
  }

  const messageCount = chat?.messages.length ?? 0
  const firstMessage = page * PAGE_SIZE
  const lastMessage = Math.min(firstMessage + PAGE_SIZE, messageCount)

  return (
    <>
      <SiteHeader />
      <main>
        <Landing />
        <div className="workspace">
          <section className="panel import-panel" id="import" aria-labelledby="import-title" tabIndex={-1}>
            <h2 id="import-title">Import a chat</h2>
            <div
              className={isDragging ? 'import-drop active' : 'import-drop'}
              onDragOver={dragFile}
              onDragLeave={(event) => {
                if (!event.currentTarget.contains(event.relatedTarget)) setIsDragging(false)
              }}
              onDrop={dropFile}
            >
              <label htmlFor="chat-file">WhatsApp chat export</label>
              <input
                id="chat-file"
                type="file"
                accept=".txt,text/plain"
                aria-describedby="import-help"
                onChange={chooseFile}
                disabled={isReading}
              />
              <p id="import-help">Choose or drop a .txt file up to 10 MB. In WhatsApp, export the chat without media.</p>
            </div>
            <p className="status" role="status">
              {isReading && 'Reading your chat…'}
              {!isReading && chat && `${formatCount(messageCount)} messages imported from ${chat.name}.`}
            </p>
            {error && <p className="error" role="alert">{error}</p>}
            {pendingImport && (
              <fieldset className="date-order">
                <legend>Date order</legend>
                <p role="alert">{pendingImport.prompt} ({pendingImport.name})</p>
                <div className="date-order-actions">
                  <button type="button" onClick={() => finishImport(pendingImport.name, pendingImport.text, 'MDY')}>
                    Month / day / year
                  </button>
                  <button type="button" onClick={() => finishImport(pendingImport.name, pendingImport.text, 'DMY')}>
                    Day / month / year
                  </button>
                  <button type="button" onClick={() => setPendingImport(null)}>Cancel</button>
                </div>
              </fieldset>
            )}
          </section>

          <Analytics key={chat?.id ?? 0} chat={chat} />
          {chat && (
            <section className="panel preview" aria-labelledby="preview-title">
              <div className="preview-heading">
                <h2 id="preview-title">Message preview</h2>
                <button type="button" onClick={clearChat} disabled={isReading}>
                  Clear preview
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
                      <span><time dateTime={message.isoDate}>{formatDate(new Date(message.isoDate))}</time> &middot; {message.time}</span>
                    </div>
                    <p className="message-text" dir="auto">{message.text}</p>
                  </li>
                ))}
              </ul>
            </section>
          )}
        </div>
      </main>
    </>
  )
}

export default App
