import json
import sqlite3
import unittest
from contextlib import closing
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock

from backend.api import ChatLensHandler
from backend.import_chat import initialize_database

CHAT = "13/12/26, 09:00 - Alice: Hello\nworld\n[14/12/26, 12:05 PM] Bob: hello world"


class LocalApiTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = Path(folder.name) / "test chat.sqlite"
        with closing(sqlite3.connect(path)) as db:
            initialize_database(db)
        self.server = SimpleNamespace(database_uri=path.as_uri() + "?mode=ro",
                                      server_port=8765, import_path=path)

    def request(self, path="", body=None, status=200, **headers):
        # Exercise the HTTP parser and handler without opening a listening socket.
        payload = body.encode() if body is not None else b""
        method = "POST" if body is not None else "GET"
        fields = {"Host": "127.0.0.1:8765", "X-ChatLens": "1", "Content-Length": len(payload), **headers}
        lines = [f"{method} /api/exports{path} HTTP/1.1", *(f"{k}: {v}" for k, v in fields.items())]
        socket = Mock()
        socket.makefile.return_value = BytesIO(("\r\n".join(lines) + "\r\n\r\n").encode() + payload)
        output = BytesIO()
        socket.sendall.side_effect = output.write
        ChatLensHandler(socket, ("127.0.0.1", 1234), self.server)
        header, data = output.getvalue().split(b"\r\n\r\n", 1)
        self.assertEqual(int(header.split()[1]), status, data)
        return json.loads(data)

    def test_import_reopen_and_search(self):
        self.assertEqual(self.request()["exports"], [])
        report = self.request(body=CHAT)
        self.assertEqual(report["longest_texting_streak"]["days"], 2)
        self.assertEqual(report["monthly"]["2026-12"], {"Alice": 1, "Bob": 1})
        self.request(body=CHAT.replace("\n", "\r\n"))
        saved = self.request()["exports"]
        self.assertEqual(len(saved), 1)
        self.assertEqual(saved[0]["total_messages"], 2)
        route = "/" + saved[0]["export_id"]
        self.assertEqual(self.request(route + "/summary"), report)
        self.server.import_path = None
        result = self.request(route + "/search", "HELLO world")
        self.assertEqual(result["occurrences_by_sender"], {"Alice": 1, "Bob": 1})
        self.request(route + "/search", "  ", 422)
        self.request(body=CHAT, status=403)

    def test_rejected_imports_do_not_save(self):
        self.request(body=CHAT, status=403, Origin="https://example.com")
        self.request(body=CHAT, status=403, **{"X-ChatLens": "0"})
        for text in ("invalid", CHAT.replace("09:00", "29:77"), CHAT + "\n14/12/26, 14:00 - C: hi"):
            self.request(body=text, status=422)
        self.assertEqual(self.request()["exports"], [])

    def test_ambiguous_date(self):
        text = "02/03/26, 12:00 am - Alice: Hi"
        self.request(body=text, status=422)
        result = self.request(body=text, **{"X-Date-Order": "DMY"})
        self.assertEqual(result["peak_date"]["value"], "2026-03-02")
