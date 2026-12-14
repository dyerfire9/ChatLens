# ChatLens

**ChatLens is a local-first web app for exploring and analyzing WhatsApp chats.** It turns a plain-text export into a readable conversation with a total message count, sender names, and timestamps. You can import exports from **Android or iPhone** and choose the date order when a date is ambiguous. The browser reads the file locally, so your messages **stay in your browser tab**.

ChatLens will also let you **search for words and phrases**, see **how many messages each participant sent**, and find **the busiest times and how activity changes month to month**.

![ChatLens home page with a sample conversation](docs/screenshots/S1.png)

## Run locally

With **Node.js 22.12 or later** and **npm**, run these commands from the project root:

```bash
cd frontend
npm ci
npm run dev
```

Open the URL printed by Vite. In WhatsApp, choose **Export chat → Without media**, then select or drop the **`.txt` file (up to 10 MB)** in ChatLens.

![ChatLens WhatsApp file importer](docs/screenshots/S2.png)

## Tech stack

| Area | Technologies |
| --- | --- |
| **Web app** | React, JavaScript (JSX), HTML, CSS, Browser File API |
| **Build and lint** | Vite, Node.js, npm, Babel, React Compiler, ESLint |
| **Local analytics** | Python CLI (`argparse`) and planned SQLite storage |
| **Reporting** | Power BI with CSV summary exports (planned) |

## Roadmap

### Future features

- [ ] **Local data pipeline** - Parse exports in Python, store messages in SQLite, and aggregate counts by date and sender.
- [ ] **Conversation insights** - Show counts by participant, busiest hours, and monthly activity.
- [ ] **Keyword and phrase search** - Show matching messages with their sender and timestamp.
- [ ] **Power BI dashboard** - Chart activity and participant counts from exported summary CSVs.

### To do afterward

- [ ] **Test the full workflow** — Compare totals across React, SQLite, and Power BI using Android and iPhone sample exports.
- [ ] **Verify offline and mobile use** — Check importing without an internet connection and browsing on small screens.
- [ ] **Document and demo** — Explain the flow from the WhatsApp export to Power BI and publish a demo with fictional chat data.
