import argparse
import re
import sqlite3
from contextlib import closing
from dataclasses import dataclass, field
from datetime import date, time
from hashlib import sha256
from pathlib import Path


CLOCK_PATTERN = (
    r"(?P<hour>[0-9]{1,2}):(?P<minute>[0-9]{2})(?::(?P<second>[0-9]{2}))?"
    r"(?:\s*(?P<period>[ap])\.?\s*m\.?)?"
)
CLOCK = re.compile(CLOCK_PATTERN, re.IGNORECASE)
TIMESTAMP = (
    r"(?P<date>[0-9]{1,4}(?P<separator>[/.-])[0-9]{1,2}(?P=separator)[0-9]{1,4}),?"
    rf"\s+(?P<time>{CLOCK_PATTERN})"
)
DATE_ORDERS = ("MDY", "DMY")
ANDROID_HEADER = re.compile(rf"^{TIMESTAMP}\s+[-\u2013\u2014]\s+(?P<entry>.*)$", re.IGNORECASE)
IPHONE_HEADER = re.compile(rf"^\[\s*{TIMESTAMP}\s*\]\s+(?P<entry>.*)$", re.IGNORECASE)
SENDER_MESSAGE = re.compile(r"^(?P<sender>.+?):[ \t]+(?P<text>.*)$")
DIRECTION_MARKS = "\u061c\u200e\u200f\ufeff"
REMOVE_DIRECTION_MARKS = str.maketrans("", "", DIRECTION_MARKS)
DIRECTION_MARK = re.compile(f"[{DIRECTION_MARKS}]")
GROUP_NOTICE = re.compile(
    r"^(?:[^:]+? (?:changed|set) (?:the |this group's? )?(?:group )?"
    r"(?:subject|name|description)(?: from| to)?"
    r"|group (?:subject|name|description) (?:changed|was changed)(?: to)?)\s*:",
    re.IGNORECASE,
)


@dataclass
class ChatMessage:
    source_line: int
    date: str
    time: str
    sender: str
    lines: list[str] = field(repr=False)

    @property
    def text(self) -> str:
        return "\n".join(self.lines)

    @property
    def timestamp(self) -> str:
        return f"{self.date}T{self.time}"


def _extract_messages(text: str) -> list[ChatMessage]:
    messages = []
    current_message = None
    normalized = text.replace("\r\n", "\n").replace("\r", "\n").removesuffix("\n")

    for source_line, line in enumerate(normalized.split("\n"), start=1):
        header_line = line.translate(REMOVE_DIRECTION_MARKS)
        header = ANDROID_HEADER.match(header_line) or IPHONE_HEADER.match(header_line)
        if header is None:
            if current_message is not None:
                current_message.lines.append(line)
            continue

        # A timestamped notice ends the previous message, even if it has no sender.
        current_message = None
        if GROUP_NOTICE.match(header["entry"]):
            continue

        # Match the header without direction marks, then recover the original body.
        entry_start = header.start("entry")
        if line != header_line:
            for mark in DIRECTION_MARK.finditer(line):
                if mark.start() >= entry_start:
                    break
                entry_start += 1
        entry = line[entry_start:].lstrip(DIRECTION_MARKS)
        match = SENDER_MESSAGE.match(entry)
        if match is None or not (sender := match["sender"].strip()):
            continue

        current_message = ChatMessage(
            source_line=source_line,
            date=header["date"],
            time=header["time"],
            sender=sender,
            lines=[match["text"]],
        )
        messages.append(current_message)

    return messages


def _date_candidates(raw_date: str) -> dict[str, date]:
    first, middle, last = re.split(r"[/.-]", raw_date)
    if len(first) == 4 and len(last) <= 2:
        year = int(first)
        month_day = {order: (int(middle), int(last)) for order in DATE_ORDERS}
    elif len(first) <= 2 and len(last) in (2, 4):
        year = int(last) + (2000 if len(last) == 2 else 0)
        month_day = {"MDY": (int(first), int(middle)), "DMY": (int(middle), int(first))}
    else:
        return {}

    candidates = {}
    for order, (month, day) in month_day.items():
        try:
            candidates[order] = date(year, month, day)
        except ValueError:
            continue

    return candidates


def _normalize_time(raw_time: str, source_line: int) -> str:
    clock = CLOCK.fullmatch(raw_time)
    if clock is None:
        raise ValueError(f"Invalid time {raw_time} on line {source_line}.")

    hour = int(clock["hour"])
    period = clock["period"]
    try:
        if period is not None:
            if not 1 <= hour <= 12:
                raise ValueError("Invalid 12-hour clock hour.")
            hour = hour % 12 + (12 if period.lower() == "p" else 0)

        return time(hour, int(clock["minute"]), int(clock["second"] or 0)).isoformat()
    except ValueError:
        raise ValueError(f"Invalid time {raw_time} on line {source_line}.") from None


def parse_whatsapp_chat(text: str, date_order: str = "AUTO") -> list[ChatMessage]:
    """Return messages in export order with ISO dates and local 24-hour times."""
    if date_order not in ("AUTO", *DATE_ORDERS):
        raise ValueError("Date order must be AUTO, MDY, or DMY.")

    messages = _extract_messages(text)
    possible_orders = list(DATE_ORDERS) if date_order == "AUTO" else [date_order]
    dates_by_message = []
    ambiguous_message = None

    for message in messages:
        candidates = _date_candidates(message.date)
        if not candidates:
            raise ValueError(f"Invalid date {message.date} on line {message.source_line}.")

        possible_orders = [order for order in possible_orders if order in candidates]
        if not possible_orders:
            location = f"date {message.date} on line {message.source_line}"
            if date_order != "AUTO":
                raise ValueError(f"The {location} does not match --date-order {date_order}.")
            raise ValueError(f"Inconsistent date order at {location}.")

        if ambiguous_message is None and len(set(candidates.values())) > 1:
            ambiguous_message = message

        dates_by_message.append(candidates)

    if len(possible_orders) > 1 and ambiguous_message is not None:
        raise ValueError(
            f"Ambiguous date {ambiguous_message.date} on line {ambiguous_message.source_line}. "
            "Run again with --date-order MDY (month first) or --date-order DMY (day first)."
        )

    for message, candidates in zip(messages, dates_by_message, strict=True):
        message.date = candidates[possible_orders[0]].isoformat()
        message.time = _normalize_time(message.time, message.source_line)

    return messages


def save_messages(database: Path, export_text: str, messages: list[ChatMessage]) -> None:
    """Store or update the messages from one export in a single transaction."""
    export_id = sha256(export_text.encode("utf-8")).hexdigest()
    rows = (
        (export_id, message.source_line, message.timestamp, message.sender, message.text)
        for message in messages
    )

    with closing(sqlite3.connect(database)) as connection, connection:
        connection.execute("BEGIN")
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS messages (
                export_id TEXT NOT NULL,
                source_line INTEGER NOT NULL,
                timestamp TEXT NOT NULL,
                sender TEXT NOT NULL,
                text TEXT NOT NULL,
                PRIMARY KEY (export_id, source_line)
            )
            """
        )
        connection.executemany(
            """
            INSERT INTO messages (export_id, source_line, timestamp, sender, text)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT (export_id, source_line) DO UPDATE SET
                timestamp = excluded.timestamp,
                sender = excluded.sender,
                text = excluded.text
            """,
            rows,
        )


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Import a local WhatsApp text export into SQLite."
    )
    parser.add_argument("export", type=Path, help="Path to the WhatsApp .txt export.")
    parser.add_argument("--db", type=Path, required=True, help="Path to the SQLite database.")
    parser.add_argument(
        "--date-order",
        choices=("AUTO", *DATE_ORDERS),
        default="AUTO",
        type=str.upper,
        help="Date order for numeric dates. Defaults to automatic detection.",
    )
    args = parser.parse_args()

    try:
        export_text = args.export.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError:
        parser.exit(1, "The export is not valid UTF-8 text.\n")
    except OSError as error:
        parser.exit(1, f"Could not read the export at {args.export}: {error.strerror}.\n")

    try:
        messages = parse_whatsapp_chat(export_text, args.date_order)
    except ValueError as error:
        parser.exit(1, f"{error}\n")

    if not messages:
        parser.exit(1, "No WhatsApp messages found. Choose a WhatsApp text export.\n")

    try:
        save_messages(args.db, export_text, messages)
    except sqlite3.Error as error:
        parser.exit(1, f"Could not save messages to {args.db}: {error}.\n")

    print(f"WhatsApp export: {args.export}")
    print(f"SQLite destination: {args.db}")
    print(f"Messages saved: {len(messages)}")


if __name__ == "__main__":
    main()
