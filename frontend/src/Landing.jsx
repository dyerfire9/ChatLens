const steps = [
  { title: 'Export from WhatsApp', description: 'Open a conversation and export it without media.' },
  { title: 'Choose the text file', description: 'Open the exported .txt file in ChatLens.' },
  { title: 'Browse the conversation', description: 'Read each message with its sender and timestamp.' },
]

function ChatMark() {
  return <span className="chat-mark" aria-hidden="true"><span /></span>
}

export function SiteHeader() {
  return (
    <header className="site-header" id="top">
      <div className="page-width site-nav">
        <a className="brand" href="#top"><ChatMark />ChatLens</a>
        <nav className="nav-links" aria-label="Main navigation">
          <a className="nav-guide" href="#how-it-works">How it works</a>
          <a className="action action-outline" href="#import">Import a chat <span aria-hidden="true">&#8595;</span></a>
        </nav>
      </div>
    </header>
  )
}

export default function Landing() {
  return (
    <>
      <section className="page-width hero" aria-labelledby="hero-title">
        <div className="hero-copy">
          <h1 id="hero-title">Your chats,<br /><em>in focus.</em></h1>
          <p className="hero-description">
            Revisit your WhatsApp conversations in a clean, readable view. Open an export and pick up any thread, from quick check-ins to plans worth remembering.
          </p>
          <div className="hero-actions">
            <a className="action action-primary" href="#import">Import a chat <span aria-hidden="true">&#8594;</span></a>
            <a className="guide-link" href="#how-it-works">How it works <span aria-hidden="true">&#8595;</span></a>
          </div>
          <p className="privacy-note"><span className="privacy-dot" aria-hidden="true" />Previews stay in this tab. Save to your device for analytics.</p>
        </div>

        <figure className="hero-visual" aria-labelledby="sample-title">
          <div className="sample-chat">
            <figcaption className="sample-header">
              <div className="sample-avatar" aria-hidden="true">S</div>
              <div>
                <p className="sample-label">Sample conversation</p>
                <p id="sample-title" className="sample-title">Saturday plans</p>
              </div>
            </figcaption>
            <div className="sample-messages">
              <p className="sample-day">Saturday, June 6</p>
              <div className="sample-message">
                <div className="sample-message-meta"><strong>Maya</strong><span>10:42 AM</span></div>
                <p>Still on for coffee this morning?</p>
              </div>
              <div className="sample-message sample-reply">
                <div className="sample-message-meta"><strong>Sam</strong><span>10:44 AM</span></div>
                <p>Yes! The little place by the park?</p>
              </div>
              <div className="sample-message">
                <div className="sample-message-meta"><strong>Maya</strong><span>10:45 AM</span></div>
                <p>Perfect. I&rsquo;ll grab us a table outside.</p>
              </div>
            </div>
          </div>
        </figure>
      </section>

      <section className="guide" id="how-it-works" aria-labelledby="guide-title" tabIndex={-1}>
        <div className="page-width guide-content">
          <h2 id="guide-title">How it works</h2>
          <ol className="steps">
            {steps.map(({ title, description }) => (
              <li key={title}>
                <h3>{title}</h3>
                <p>{description}</p>
              </li>
            ))}
          </ol>
        </div>
      </section>
    </>
  )
}
