# ChatLens

**ChatLens is a local-first web app for exploring WhatsApp chats.** Preview Android and iPhone text exports in your browser, including multiline messages and ambiguous dates. For one-to-one chats, you can also save a copy on this computer, search messages, and explore weekly and monthly activity.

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

## Local analytics and search

The preview works without Python. To enable saving, open a second PowerShell terminal at the project root and run this command with Python 3.10 or later.

```powershell
py -m backend.api --db "$env:LOCALAPPDATA\ChatLens.sqlite" --allow-import
```

Keep both terminals running. After importing a text file, choose **Save & analyze preview**. Use **Browse saved chats** to reopen a report. Switch between monthly and weekly counts or search for a word or phrase. Search ignores case and accepts line breaks between words.

Previewing a file keeps it in the tab. Saving writes message text, sender names and timestamps to an unencrypted SQLite file. Clearing a preview or closing a report leaves saved data on disk. Reimporting the same export updates it. A changed export creates a separate report.

Vite forwards requests under `/api/` to `127.0.0.1:8765`. Keep both servers on the loopback interface. To use an existing database in read-only mode, omit `--allow-import`. To import from the command line, run the following command.

```powershell
py backend/import_chat.py "sample-chat.txt" --db "$env:LOCALAPPDATA\ChatLens.sqlite" --summary
```

| Endpoint | Response |
| --- | --- |
| `GET /api/exports` | Saved one-to-one chats and message counts |
| `POST /api/exports` | Save a UTF-8 text export and return its summary when imports are enabled |
| `GET /api/exports/{export_id}/summary` | Participant, streak, media and activity metrics |
| `POST /api/exports/{export_id}/search` | Counts and matching messages for a plain-text query |

Both POST routes require `X-ChatLens: 1`. For ambiguous dates, include `X-Date-Order: MDY` or `X-Date-Order: DMY` when saving.

## Checks

Run from the project root after installing frontend dependencies.

```powershell
py -m unittest backend.test_api
node --test frontend/src/parseWhatsAppChat.test.js
npm --prefix frontend run lint
npm --prefix frontend run build
```

## Tech stack

| Area | Technologies |
| --- | --- |
| **Web app** | React, JavaScript (JSX), HTML, CSS, Browser File API |
| **Build and lint** | Vite, Node.js, npm, Babel, React Compiler, ESLint |
| **Local analytics** | Python CLI, SQLite, and a local Python HTTP API |
| **Reporting** | Power BI with CSV summary exports (planned) |

## Roadmap

- [ ] Export CSV summaries for a Power BI dashboard.
