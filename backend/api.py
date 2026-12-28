from __future__ import annotations

import argparse
import json
import re
import sqlite3
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from itertools import groupby
from operator import itemgetter
from pathlib import Path

from .import_chat import (
    _create_activity_views, _search_messages, _summarize_activity,
    initialize_database, parse_whatsapp_chat, save_messages,
)


HOST = "127.0.0.1"
DEFAULT_PORT = 8765
SUMMARY_PATH = re.compile(r"/api/exports/([0-9a-f]{64})/summary")
SEARCH_PATH = re.compile(r"/api/exports/([0-9a-f]{64})/search")
MAX_BYTES = 10 * 1024 * 1024


def _list_exports(connection: sqlite3.Connection) -> list[dict]:
    sender_stats = connection.execute(
        """
        SELECT export_id, sender, count(*), min(timestamp), max(timestamp)
        FROM messages
        GROUP BY export_id, sender
        ORDER BY export_id, sender
        """
    )
    exports = []
    for export_id, group in groupby(sender_stats, key=itemgetter(0)):
        participants = list(group)
        if len(participants) > 2:
            continue
        exports.append({
            "export_id": export_id,
            "participants": [row[1] for row in participants],
            "total_messages": sum(row[2] for row in participants),
            "first_timestamp": min(row[3] for row in participants),
            "last_timestamp": max(row[4] for row in participants),
        })
    return sorted(exports, key=itemgetter("last_timestamp"), reverse=True)


class ChatLensServer(ThreadingHTTPServer):
    def __init__(self, database_uri: str, port: int, import_path: Path | None = None):
        self.database_uri = database_uri
        self.import_path = import_path
        super().__init__((HOST, port), ChatLensHandler)


class ChatLensHandler(BaseHTTPRequestHandler):
    server: ChatLensServer

    def _send_json(self, status: int, data: dict) -> None:
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _local_request(self) -> bool:
        port = self.server.server_port
        allowed_hosts = {f"{HOST}:{port}", f"localhost:{port}"}
        if port == 80:
            allowed_hosts.update((HOST, "localhost"))
        request_hosts = self.headers.get_all("Host", [])
        if len(request_hosts) != 1 or request_hosts[0].lower() not in allowed_hosts:
            self._send_json(400, {"error": "Use the local ChatLens API address."})
            return False
        origin = self.headers.get("Origin")
        if origin and not re.fullmatch(r"http://(?:127\.0\.0\.1|localhost):\d+", origin):
            self._send_json(403, {"error": "Use the local ChatLens app."})
            return False
        return True

    def do_POST(self) -> None:
        if not self._local_request():
            return
        search = SEARCH_PATH.fullmatch(self.path)
        if not search and self.path != "/api/exports":
            self._send_json(404, {"error": "API route not found."})
            return
        if not search and self.server.import_path is None:
            self._send_json(403, {"error": "Restart the local API with --allow-import to save chats."})
            return
        if self.headers.get("X-ChatLens") != "1":
            self._send_json(403, {"error": "Use the ChatLens app."})
            return
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= (2048 if search else MAX_BYTES):
                self._send_json(413, {"error": "Request is empty or too large."})
                return
            raw = self.rfile.read(size)
            if len(raw) != size:
                raise ValueError("Incomplete request.")
            text = raw.decode("utf-8-sig")
            if search:
                query = text.strip()
                if not query:
                    raise ValueError("Enter a word or phrase.")
                with closing(sqlite3.connect(self.server.database_uri, uri=True)) as db:
                    db.execute("BEGIN")
                    if not db.execute("SELECT 1 FROM messages WHERE export_id = ? LIMIT 1", (search[1],)).fetchone():
                        self._send_json(404, {"error": "Chat export not found."})
                        return
                    result = _search_messages(db, search[1], query)
            else:
                order = self.headers.get("X-Date-Order", "AUTO")
                text = text.replace("\r\n", "\n").replace("\r", "\n")
                messages = parse_whatsapp_chat(text, order)
                if not messages or len({m.sender for m in messages}) > 2:
                    raise ValueError("Choose a one-to-one WhatsApp chat for analytics.")
                result = save_messages(self.server.import_path, text, messages, include_summary=True)
        except ValueError as error:
            self._send_json(422, {"error": str(error)})
            return
        except sqlite3.Error:
            self._send_json(503, {"error": "Could not access the local chat database."})
            return
        self._send_json(200, result)

    def do_GET(self) -> None:
        if not self._local_request():
            return

        path, _, _ = self.path.partition("?")
        summary_path = SUMMARY_PATH.fullmatch(path)
        if path != "/api/exports" and summary_path is None:
            self._send_json(404, {"error": "API route not found."})
            return

        try:
            with closing(sqlite3.connect(self.server.database_uri, uri=True)) as connection, connection:
                # Keep multi-query summaries on one snapshot while the importer writes separately.
                connection.execute("BEGIN")
                if summary_path is None:
                    status, data = 200, {"exports": _list_exports(connection)}
                else:
                    export_id = summary_path[1]
                    exists = connection.execute(
                        "SELECT 1 FROM messages WHERE export_id = ? LIMIT 1", (export_id,)
                    ).fetchone()
                    if exists is None:
                        status, data = 404, {"error": "Chat export not found."}
                    else:
                        # Older databases can serve summaries without a persistent schema update.
                        _create_activity_views(connection, temporary=True)
                        status, data = 200, _summarize_activity(connection, export_id)
        except ValueError as error:
            self._send_json(422, {"error": str(error)})
            return
        except sqlite3.Error:
            self._send_json(503, {"error": "The local chat database could not be read."})
            return

        self._send_json(status, data)


def main() -> None:
    parser = argparse.ArgumentParser(description="Serve ChatLens reports over a local HTTP API.")
    parser.add_argument("--db", type=Path, required=True, help="Path to the imported chat database.")
    parser.add_argument("--allow-import", action="store_true", help="Allow saving chats from the local app.")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help="Local port (default: 8765).")
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("--port must be between 1 and 65535.")

    database = args.db.resolve()
    database_uri = database.as_uri() + "?mode=ro"
    try:
        if args.allow_import:
            with closing(sqlite3.connect(database)) as db, db:
                initialize_database(db)
        with closing(sqlite3.connect(database_uri, uri=True)) as connection:
            connection.execute("SELECT 1 FROM messages LIMIT 1").fetchone()
    except sqlite3.Error:
        parser.exit(1, "Could not open a ChatLens database. Import a chat with --db first.\n")

    try:
        with ChatLensServer(database_uri, args.port, database if args.allow_import else None) as server:
            print(f"ChatLens API running at http://{HOST}:{args.port}/api/exports", flush=True)
            server.serve_forever()
    except KeyboardInterrupt:
        return
    except OSError as error:
        parser.exit(1, f"Could not start the local ChatLens API: {error}\n")


if __name__ == "__main__":
    main()
