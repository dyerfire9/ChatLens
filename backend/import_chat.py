import argparse
import json
import re
import sqlite3
from collections import Counter, defaultdict
from collections.abc import Iterable
from contextlib import closing
from dataclasses import dataclass, field
from datetime import date, time, timedelta
from hashlib import sha256
from pathlib import Path
from unicodedata import normalize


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


def _create_activity_views(connection: sqlite3.Connection) -> None:
    connection.execute(
        """
        CREATE VIEW IF NOT EXISTS daily_activity AS
        SELECT export_id, substr(timestamp, 1, 10) AS day, sender,
               count(*) AS message_count
        FROM messages
        GROUP BY export_id, day, sender
        """
    )
    connection.execute(
        """
        CREATE VIEW IF NOT EXISTS hourly_activity AS
        SELECT export_id, (CAST(strftime('%w', timestamp) AS INTEGER) + 6) % 7 AS weekday,
               CAST(substr(timestamp, 12, 2) AS INTEGER) AS hour,
               count(*) AS message_count
        FROM messages
        GROUP BY export_id, weekday, hour
        """
    )


def _longest_streak(days: Iterable[str]) -> dict:
    best_days = 0
    best_start = best_end = None
    previous = None
    streak_days = 0
    streak_start = None

    for day_key in sorted(days):
        day = date.fromisoformat(day_key)
        if previous is None or (day - previous).days != 1:
            streak_start = day_key
            streak_days = 0

        streak_days += 1
        if streak_days > best_days:
            best_days = streak_days
            best_start, best_end = streak_start, day_key

        previous = day

    return {"days": best_days, "start_date": best_start, "end_date": best_end}


def _message_milestones(connection: sqlite3.Connection, export_id: str) -> list[dict]:
    rows = connection.execute(
        """
        WITH ranked_messages AS (
            SELECT source_line, timestamp, sender,
                   row_number() OVER (ORDER BY timestamp, source_line) AS message_number
            FROM messages
            WHERE export_id = ?
        )
        SELECT message_number, source_line, timestamp, sender
        FROM ranked_messages
        WHERE message_number = 1 OR message_number % 1000 = 0
        ORDER BY message_number
        """,
        (export_id,),
    )
    return [
        {
            "message_number": message_number,
            "source_line": source_line,
            "timestamp": timestamp,
            "sender": sender,
        }
        for message_number, source_line, timestamp, sender in rows
    ]


def _summarize_activity(connection: sqlite3.Connection, export_id: str) -> dict:
    counts_by_day = defaultdict(Counter)
    participant_totals = Counter()
    participant_active_days = Counter()
    for day, sender, count in connection.execute(
        """
        SELECT day, sender, message_count FROM daily_activity WHERE export_id = ?
        """,
        (export_id,),
    ):
        counts_by_day[day][sender] = count
        participant_totals[sender] += count
        participant_active_days[sender] += 1

    if not counts_by_day:
        raise ValueError("This export has no messages to summarize.")
    if len(participant_totals) > 2:
        raise ValueError("Activity summaries support one-to-one chats with up to two senders.")

    senders = sorted(participant_totals)
    first_day = date.fromisoformat(min(counts_by_day))
    last_day = date.fromisoformat(max(counts_by_day))
    calendar_days = (last_day - first_day).days + 1
    total_messages = sum(participant_totals.values())
    shared_days = {
        day: sum(counts.values()) for day, counts in counts_by_day.items() if len(counts) == 2
    }
    daily = {}
    weekly = defaultdict(Counter)
    monthly = defaultdict(Counter)
    for offset in range(calendar_days):
        day = first_day + timedelta(days=offset)
        day_key = day.isoformat()
        counts = counts_by_day.get(day_key, {})
        by_sender = {sender: counts.get(sender, 0) for sender in senders}
        daily[day_key] = by_sender
        week_start = day - timedelta(days=day.weekday())
        weekly[week_start.isoformat()].update(by_sender)
        monthly[day_key[:7]].update(by_sender)

    hour_totals = Counter()
    weekday_totals = Counter()
    weekday_hour_counts = [[0] * 24 for _ in range(7)]
    for weekday, hour, count in connection.execute(
        """
        SELECT weekday, hour, message_count FROM hourly_activity WHERE export_id = ?
        """,
        (export_id,),
    ):
        hour_totals[hour] += count
        weekday_totals[weekday] += count
        weekday_hour_counts[weekday][hour] = count

    # Break ties by using the earliest date, hour, or weekday.
    peak_date = max(daily, key=lambda day: sum(daily[day].values()))
    peak_hour = min(hour_totals, key=lambda hour: (-hour_totals[hour], hour))
    peak_weekday = min(weekday_totals, key=lambda day: (-weekday_totals[day], day))

    return {
        "export_id": export_id,
        "total_messages": total_messages,
        "calendar_days": calendar_days,
        "active_days": len(counts_by_day),
        "shared_active_days": len(shared_days),
        "average_messages_per_day": total_messages / calendar_days,
        "average_messages_per_active_day": total_messages / len(counts_by_day),
        "average_messages_per_shared_day": (
            sum(shared_days.values()) / len(shared_days) if shared_days else None
        ),
        "participants": {
            sender: {
                "message_count": participant_totals[sender],
                "message_share": participant_totals[sender] / total_messages,
                "active_days": participant_active_days[sender],
            }
            for sender in senders
        },
        "peak_date": {"value": peak_date, "message_count": sum(daily[peak_date].values())},
        "peak_hour": {"value": peak_hour, "message_count": hour_totals[peak_hour]},
        "peak_weekday": {"value": peak_weekday, "message_count": weekday_totals[peak_weekday]},
        "longest_texting_streak": _longest_streak(counts_by_day),
        "longest_shared_streak": _longest_streak(shared_days),
        "message_milestones": _message_milestones(connection, export_id),
        "weekday_hour_counts": weekday_hour_counts,  # Monday first, midnight first
        "daily": daily,
        "weekly": weekly,
        "monthly": monthly,
    }


def _phrase_key(phrase: str) -> str:
    return " ".join(normalize("NFC", phrase.casefold()).split())


def _search_messages(connection: sqlite3.Connection, export_id: str, query: str) -> dict:
    folded_query = _phrase_key(query)
    # Treat the phrase literally, with flexible whitespace between its words.
    pattern = r"\s+".join(re.escape(part) for part in folded_query.split())
    if re.match(r"\w", folded_query[0]):
        pattern = r"(?<!\w)" + pattern
    if re.match(r"\w", folded_query[-1]):
        pattern += r"(?!\w)"
    search_pattern = re.compile(pattern)

    occurrences_by_sender = Counter()
    matches = []
    for source_line, timestamp, sender, text in connection.execute(
        """
        SELECT source_line, timestamp, sender, text
        FROM messages
        WHERE export_id = ?
        ORDER BY timestamp, source_line
        """,
        (export_id,),
    ):
        occurrences_by_sender.setdefault(sender, 0)
        if len(occurrences_by_sender) > 2:
            raise ValueError("Search supports one-to-one chats with up to two senders.")

        folded_text = normalize("NFC", text.casefold())
        occurrences = sum(1 for _ in search_pattern.finditer(folded_text))
        if occurrences:
            occurrences_by_sender[sender] += occurrences
            matches.append({
                "source_line": source_line,
                "timestamp": timestamp,
                "sender": sender,
                "text": text,
                "occurrences": occurrences,
            })

    return {
        "export_id": export_id,
        "query": query,
        "total_occurrences": sum(occurrences_by_sender.values()),
        "matching_message_count": len(matches),
        "occurrences_by_sender": occurrences_by_sender,
        "matches": matches,
    }


def _saved_phrases(
    connection: sqlite3.Connection,
    export_id: str,
    *,
    pin_phrase: str | None,
    unpin_phrase: str | None,
) -> dict:
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS saved_phrases (
            export_id TEXT NOT NULL,
            phrase_key TEXT NOT NULL,
            phrase TEXT NOT NULL,
            PRIMARY KEY (export_id, phrase_key)
        )
        """
    )

    if pin_phrase is not None:
        phrase_key = _phrase_key(pin_phrase)
        connection.execute(
            """
            INSERT INTO saved_phrases (export_id, phrase_key, phrase)
            VALUES (?, ?, ?)
            ON CONFLICT (export_id, phrase_key) DO NOTHING
            """,
            (export_id, phrase_key, pin_phrase),
        )
        phrase, = connection.execute(
            "SELECT phrase FROM saved_phrases WHERE export_id = ? AND phrase_key = ?",
            (export_id, phrase_key),
        ).fetchone()
        return {"export_id": export_id, "phrase": phrase, "pinned": True}

    if unpin_phrase is not None:
        connection.execute(
            "DELETE FROM saved_phrases WHERE export_id = ? AND phrase_key = ?",
            (export_id, _phrase_key(unpin_phrase)),
        )
        return {"export_id": export_id, "phrase": unpin_phrase, "pinned": False}

    phrases = []
    for (phrase,) in connection.execute(
        "SELECT phrase FROM saved_phrases WHERE export_id = ? ORDER BY phrase_key",
        (export_id,),
    ):
        result = _search_messages(connection, export_id, phrase)
        matches = result["matches"]
        phrases.append({
            "phrase": phrase,
            "total_occurrences": result["total_occurrences"],
            "matching_message_count": result["matching_message_count"],
            "occurrences_by_sender": result["occurrences_by_sender"],
            "first_match": matches[0] if matches else None,
            "latest_match": matches[-1] if matches else None,
        })
    return {"export_id": export_id, "saved_phrases": phrases}


def save_messages(
    database: Path,
    export_text: str,
    messages: list[ChatMessage],
    *,
    include_summary: bool = False,
    search_query: str | None = None,
    pin_phrase: str | None = None,
    unpin_phrase: str | None = None,
    list_saved_phrases: bool = False,
) -> dict | None:
    """Store or update the messages from one export in a single transaction."""
    if sum((
        include_summary,
        search_query is not None,
        pin_phrase is not None,
        unpin_phrase is not None,
        list_saved_phrases,
    )) > 1:
        raise ValueError("Choose one chat report or saved phrase action at a time.")

    if search_query is not None:
        search_query = search_query.strip()
        if not search_query:
            raise ValueError("Enter a word or phrase with --search.")

    pin_phrase = " ".join(pin_phrase.split()) if pin_phrase is not None else None
    unpin_phrase = " ".join(unpin_phrase.split()) if unpin_phrase is not None else None
    if pin_phrase == "" or unpin_phrase == "":
        raise ValueError("Enter a word or phrase to pin or unpin.")

    manages_saved_phrases = list_saved_phrases or pin_phrase is not None or unpin_phrase is not None
    if manages_saved_phrases and len({message.sender for message in messages}) > 2:
        raise ValueError("Saved phrases support one-to-one chats with up to two senders.")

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
        _create_activity_views(connection)
        if search_query is not None:
            return _search_messages(connection, export_id, search_query)
        if manages_saved_phrases:
            return _saved_phrases(connection, export_id, pin_phrase=pin_phrase, unpin_phrase=unpin_phrase)
        return _summarize_activity(connection, export_id) if include_summary else None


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
    report = parser.add_mutually_exclusive_group()
    report.add_argument(
        "--summary",
        action="store_true",
        help="Print one-to-one chat activity as JSON after importing.",
    )
    report.add_argument(
        "--search",
        metavar="PHRASE",
        help="Search one-to-one chat messages and print the matches and counts as JSON.",
    )
    report.add_argument("--pin-phrase", metavar="PHRASE", help="Save a phrase for this chat.")
    report.add_argument("--unpin-phrase", metavar="PHRASE", help="Remove a saved phrase from this chat.")
    report.add_argument(
        "--saved-phrases",
        action="store_true",
        help="List saved phrases with counts and first and latest matches as JSON.",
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
        result = save_messages(
            args.db,
            export_text,
            messages,
            include_summary=args.summary,
            search_query=args.search,
            pin_phrase=args.pin_phrase,
            unpin_phrase=args.unpin_phrase,
            list_saved_phrases=args.saved_phrases,
        )
    except sqlite3.Error as error:
        parser.exit(1, f"Could not save messages to {args.db}: {error}.\n")
    except ValueError as error:
        parser.exit(1, f"{error}\n")

    if result is not None:
        print(json.dumps(result, indent=2))
        return

    print(f"WhatsApp export: {args.export}")
    print(f"SQLite destination: {args.db}")
    print(f"Messages saved: {len(messages)}")


if __name__ == "__main__":
    main()
