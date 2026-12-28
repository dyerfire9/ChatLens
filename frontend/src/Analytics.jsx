import { useState } from 'react'

const format = new Intl.NumberFormat().format
const offline = 'Start the local Python API on port 8765, then try again.'

async function request(path, body, order) {
  const options = body === undefined ? {} : {
    method: 'POST',
    headers: { 'X-ChatLens': '1', ...(order && { 'X-Date-Order': order }) },
    body,
  }
  const response = await fetch('/api/exports' + path, { ...options, cache: 'no-store' })
    .catch(() => { throw new Error(offline) })
  const data = await response.json().catch(() => null)
  if (!response.ok || !data) throw new Error(data?.error || offline)
  return data
}

function Search({ id }) {
  const [results, setResults] = useState(null)
  const [limit, setLimit] = useState(25)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  async function search(event) {
    event.preventDefault()
    const query = event.currentTarget.elements.phrase.value.trim()
    if (!query || busy) return
    setBusy(true)
    setError('')
    setResults(null)
    try {
      setResults(await request('/' + id + '/search', query))
      setLimit(25)
    } catch (failure) {
      setError(failure.message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="report-search">
      <form onSubmit={search} className="report-actions">
        <input name="phrase" type="search" aria-label="Search saved chat" placeholder="Word or phrase"
          maxLength={256} required autoComplete="off" disabled={busy} />
        <button disabled={busy}>{busy ? 'Searching…' : 'Search chat'}</button>
      </form>
      {error && <p className="error" role="alert">{error}</p>}
      {results && <>
        <p role="status">{format(results.total_occurrences)} occurrences of “{results.query}” in {format(results.matching_message_count)} messages</p>
        <ul className="messages">
          {results.matches.slice(0, limit).map(match => (
            <li key={match.source_line}>
              <div className="message-heading"><strong dir="auto">{match.sender}</strong>
                <time>{match.timestamp.replace('T', ' ')}</time></div>
              <p className="message-text" dir="auto">{match.text}</p>
            </li>
          ))}
        </ul>
        {limit < results.matches.length && <button onClick={() => setLimit(limit + 25)}>Show more</button>}
      </>}
    </div>
  )
}

function Report({ data }) {
  const [period, setPeriod] = useState('monthly')
  const rows = Object.entries(data[period]).map(([date, counts]) =>
    [date, Object.values(counts).reduce((a, b) => a + b, 0)])
  const max = rows.reduce((peak, [, n]) => Math.max(peak, n), 1)
  return (
    <>
      <div className="report-stats">
        <p>Messages<strong>{format(data.total_messages)}</strong></p>
        <p>Active days<strong>{format(data.active_days)}</strong></p>
        <p>Longest streak<strong>{format(data.longest_texting_streak.days)} days</strong></p>
        <p>Peak hour<strong>{String(data.peak_hour.value).padStart(2, '0')}:00</strong></p>
      </div>
      {Object.entries(data.participants).map(([name, stats]) => (
        <div className="report-row" key={name}>
          <bdi>{name}</bdi><progress aria-label={name} value={stats.message_share} max="1" />
          <strong>{format(stats.message_count)}</strong>
        </div>
      ))}
      <div className="report-actions">
        <h3>Messages over time</h3>
        <select aria-label="Activity interval" value={period} onChange={e => setPeriod(e.target.value)}>
          <option value="monthly">Monthly</option><option value="weekly">Weekly</option>
        </select>
      </div>
      <div className="report-chart" tabIndex={0} role="region" aria-label="Activity counts">
        {rows.map(([date, count]) => (
          <div key={date} className="report-row">
            <time>{date}</time><progress aria-label={date} value={count} max={max} />
            <span>{format(count)}</span>
          </div>
        ))}
      </div>
      <Search id={data.export_id} />
    </>
  )
}

export default function Analytics({ chat }) {
  const [exports, setExports] = useState(null)
  const [report, setReport] = useState(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  async function load(path, save = false) {
    setBusy(true)
    setError('')
    setReport(null)
    try {
      const data = await request(path, save ? chat.text : undefined, save ? chat.dateOrder : undefined)
      setExports(data.exports ?? null)
      if (!data.exports) setReport(data)
    } catch (failure) {
      setError(failure.message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <section className="panel analytics" aria-label="Local analytics">
      <h2>Local analytics</h2>
      <p>Save a one-to-one chat to SQLite on this computer for reports and search. Clearing the preview keeps saved chats.</p>
      <div className="report-actions">
        {chat && <button disabled={busy} onClick={() => load('', true)}>Save &amp; analyze preview</button>}
        <button disabled={busy} onClick={() => load('')}>Browse saved chats</button>
        {(report || exports) && <button disabled={busy} onClick={() => {
          setReport(null)
          setExports(null)
          setError('')
        }}>Close</button>}
      </div>
      {busy && <p role="status">Loading local data…</p>}
      {error && <p role="alert" className="error">{error}</p>}
      {exports?.length === 0 && <p>No saved chats yet.</p>}
      {exports?.map(item => (
        <button key={item.export_id} disabled={busy} onClick={() => load('/' + item.export_id + '/summary')}>
          {item.participants.join(' & ')} · {format(item.total_messages)} messages · {item.last_timestamp.slice(0, 10)}
        </button>
      ))}
      {report && <Report key={report.export_id} data={report} />}
    </section>
  )
}
