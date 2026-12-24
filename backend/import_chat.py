import argparse
import json
import re
import sqlite3
from collections import Counter, defaultdict, deque
from collections.abc import Iterable
from contextlib import closing
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from hashlib import sha256
from pathlib import Path
from statistics import median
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
DEFAULT_SESSION_GAP_HOURS = 6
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
MEDIA_LABELS = {
    "voice note omitted": "voice_notes",
    "voice message omitted": "voice_notes",
    "image omitted": "photos",
    "photo omitted": "photos",
    "sticker omitted": "stickers",
    "media omitted": "unclassified",
    "audio omitted": "unclassified",
}
IPHONE_ATTACHMENT = re.compile(r"^<attached:\s*(?P<name>[^>]+)>", re.IGNORECASE)
ANDROID_ATTACHMENT = re.compile(r"^(?P<name>.+?)\s+\(file attached\)(?:\s|$)", re.IGNORECASE)
VOICE_ATTACHMENT = re.compile(r"(?:^|[-_ ])(?:ptt|voice[-_ ](?:note|message))[-_ .]")
STICKER_ATTACHMENT = re.compile(r"(?:^|[-_ ])(?:stk|sticker)[-_ .]")
PHOTO_EXTENSIONS = {".jpg", ".jpeg", ".png", ".heic", ".heif"}
RITUAL_PHRASES = {
    "good_morning": ("good morning",),
    "good_night": ("good night", "goodnight"),
}
# Keep flags, keycaps, skin tones, and joined emoji together when counting.
# Emoji presentation ranges from Unicode 16.0, excluding flag and skin-tone components.
EMOJI_PRESENTATION = (
    r"\u231a-\u231b\u23e9-\u23ec\u23f0\u23f3\u25fd-\u25fe\u2614-\u2615\u2648-\u2653"
    r"\u267f\u2693\u26a1\u26aa-\u26ab\u26bd-\u26be\u26c4-\u26c5\u26ce\u26d4\u26ea"
    r"\u26f2-\u26f3\u26f5\u26fa\u26fd\u2705\u270a-\u270b\u2728\u274c\u274e\u2753-\u2755"
    r"\u2757\u2795-\u2797\u27b0\u27bf\u2b1b-\u2b1c\u2b50\u2b55\U0001f004\U0001f0cf"
    r"\U0001f18e\U0001f191-\U0001f19a\U0001f201\U0001f21a\U0001f22f\U0001f232-\U0001f236"
    r"\U0001f238-\U0001f23a\U0001f250-\U0001f251\U0001f300-\U0001f320"
    r"\U0001f32d-\U0001f335\U0001f337-\U0001f37c\U0001f37e-\U0001f393"
    r"\U0001f3a0-\U0001f3ca\U0001f3cf-\U0001f3d3\U0001f3e0-\U0001f3f0\U0001f3f4"
    r"\U0001f3f8-\U0001f3fa\U0001f400-\U0001f43e\U0001f440\U0001f442-\U0001f4fc"
    r"\U0001f4ff-\U0001f53d\U0001f54b-\U0001f54e\U0001f550-\U0001f567\U0001f57a"
    r"\U0001f595-\U0001f596\U0001f5a4\U0001f5fb-\U0001f64f\U0001f680-\U0001f6c5"
    r"\U0001f6cc\U0001f6d0-\U0001f6d2\U0001f6d5-\U0001f6d7\U0001f6dc-\U0001f6df"
    r"\U0001f6eb-\U0001f6ec\U0001f6f4-\U0001f6fc\U0001f7e0-\U0001f7eb\U0001f7f0"
    r"\U0001f90c-\U0001f93a\U0001f93c-\U0001f945\U0001f947-\U0001f9ff"
    r"\U0001fa70-\U0001fa7c\U0001fa80-\U0001fa89\U0001fa8f-\U0001fac6"
    r"\U0001face-\U0001fadc\U0001fadf-\U0001fae9\U0001faf0-\U0001faf8"
)
EMOJI_TEXT_PRESENTATION = (
    r"\u00a9\u00ae\u203c\u2049\u2122\u2139\u2194-\u2199\u21a9-\u21aa\u2328\u23cf"
    r"\u23ed-\u23ef\u23f1-\u23f2\u23f8-\u23fa\u24c2\u25aa-\u25ab\u25b6\u25c0"
    r"\u25fb-\u25fc\u2600-\u2604\u260e\u2611\u2618\u261d\u2620\u2622-\u2623\u2626\u262a"
    r"\u262e-\u262f\u2638-\u263a\u2640\u2642\u265f-\u2660\u2663\u2665-\u2666\u2668\u267b"
    r"\u267e\u2692\u2694-\u2697\u2699\u269b-\u269c\u26a0\u26a7\u26b0-\u26b1\u26c8\u26cf"
    r"\u26d1\u26d3\u26e9\u26f0-\u26f1\u26f4\u26f7-\u26f9\u2702\u2708-\u2709\u270c-\u270d"
    r"\u270f\u2712\u2714\u2716\u271d\u2721\u2733-\u2734\u2744\u2747\u2763-\u2764\u27a1"
    r"\u2934-\u2935\u2b05-\u2b07\u3030\u303d\u3297\u3299\U0001f170-\U0001f171"
    r"\U0001f17e-\U0001f17f\U0001f202\U0001f237\U0001f321\U0001f324-\U0001f32c\U0001f336"
    r"\U0001f37d\U0001f396-\U0001f397\U0001f399-\U0001f39b\U0001f39e-\U0001f39f"
    r"\U0001f3cb-\U0001f3ce\U0001f3d4-\U0001f3df\U0001f3f3\U0001f3f5\U0001f3f7\U0001f43f"
    r"\U0001f441\U0001f4fd\U0001f549-\U0001f54a\U0001f56f-\U0001f570"
    r"\U0001f573-\U0001f579\U0001f587\U0001f58a-\U0001f58d\U0001f590\U0001f5a5\U0001f5a8"
    r"\U0001f5b1-\U0001f5b2\U0001f5bc\U0001f5c2-\U0001f5c4\U0001f5d1-\U0001f5d3"
    r"\U0001f5dc-\U0001f5de\U0001f5e1\U0001f5e3\U0001f5e8\U0001f5ef\U0001f5f3\U0001f5fa"
    r"\U0001f6cb\U0001f6cd-\U0001f6cf\U0001f6e0-\U0001f6e5\U0001f6e9\U0001f6f0\U0001f6f3"
)
EMOJI_BASE = rf"[\u263a\u2764{EMOJI_PRESENTATION}]|[{EMOJI_TEXT_PRESENTATION}](?=\ufe0f)"
EMOJI_COMPONENT = rf"(?:{EMOJI_BASE})\ufe0f?[\U0001f3fb-\U0001f3ff]?"
EMOJI = re.compile(
    rf"[#*0-9]\ufe0f?\u20e3|[\U0001f1e6-\U0001f1ff]{{2}}"
    rf"|\U0001f3f4[\U000e0061-\U000e007a]+\U000e007f"
    rf"|{EMOJI_COMPONENT}(?:\u200d{EMOJI_COMPONENT})*"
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


def _create_activity_views(connection: sqlite3.Connection, *, temporary: bool = False) -> None:
    create_view = "CREATE TEMP VIEW" if temporary else "CREATE VIEW"
    connection.execute(
        f"""
        {create_view} IF NOT EXISTS daily_activity AS
        SELECT export_id, substr(timestamp, 1, 10) AS day, sender,
               count(*) AS message_count
        FROM messages
        GROUP BY export_id, day, sender
        """
    )
    connection.execute(
        f"""
        {create_view} IF NOT EXISTS hourly_activity AS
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


def _media_details(message: str) -> tuple[str | None, str]:
    first_line, _, remaining_lines = message.partition("\n")
    first_line = first_line.translate(REMOVE_DIRECTION_MARKS).strip()
    label = first_line.removeprefix("<").removesuffix(">").strip().casefold()
    if label in MEDIA_LABELS:
        return MEDIA_LABELS[label], remaining_lines

    attachment = IPHONE_ATTACHMENT.match(first_line) or ANDROID_ATTACHMENT.match(first_line)
    if attachment is None:
        return None, message

    caption = "\n".join((first_line[attachment.end():].lstrip(), remaining_lines))
    name = attachment["name"].strip().casefold()
    if STICKER_ATTACHMENT.search(name):
        return "stickers", caption
    if VOICE_ATTACHMENT.search(name):
        return "voice_notes", caption
    extension = Path(name).suffix
    if extension in PHOTO_EXTENSIONS:
        return "photos", caption
    if extension in {".aac", ".m4a", ".mp3", ".ogg", ".opus", ".wav"}:
        return "unclassified", caption
    return None, caption


def _busiest_week(daily: dict) -> dict:
    window = deque()
    window_days = min(7, len(daily))
    window_total = 0
    busiest = {"message_count": -1}
    for day, sender_counts in daily.items():
        day_total = sum(sender_counts.values())
        window.append((day, day_total))
        window_total += day_total
        if len(window) > window_days:
            window_total -= window.popleft()[1]
        if len(window) == window_days and window_total > busiest["message_count"]:
            busiest = {
                "start_date": window[0][0],
                "end_date": day,
                "days": window_days,
                "message_count": window_total,
            }
    return busiest


def _top_counts(counts: Counter, label: str) -> list[dict]:
    return [
        {label: value, "count": count}
        for value, count in sorted(counts.items(), key=lambda item: (-item[1], item[0]))[:5]
    ]


def _saved_phrase_names(connection: sqlite3.Connection, export_id: str) -> list[str]:
    exists = connection.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'saved_phrases'"
    ).fetchone()
    if not exists:
        return []
    return [
        phrase
        for (phrase,) in connection.execute(
            "SELECT phrase FROM saved_phrases WHERE export_id = ? ORDER BY phrase_key",
            (export_id,),
        )
    ]


def _conversation_metrics(
    connection: sqlite3.Connection,
    export_id: str,
    senders: list[str],
    session_gap_hours: int,
    monthly_totals: dict,
    monthly_peaks: dict,
) -> dict:
    reply_times = {sender: [] for sender in senders}
    session_lengths: list[int] = []
    longest_session = {"message_count": 0}
    media_totals = {"voice_notes": 0, "photos": 0, "stickers": 0, "unclassified": 0}
    monthly_media = defaultdict(Counter)
    emoji_by_sender = {sender: Counter() for sender in senders}
    monthly_emoji = defaultdict(Counter)
    saved_phrases = set(_saved_phrase_names(connection, export_id))
    firsts_by_key = {_phrase_key(phrase): phrase for phrase in sorted(saved_phrases)}
    firsts_by_key.setdefault("i love you", "I love you")
    first_phrase_patterns = {
        phrase: re.compile(_phrase_pattern(phrase)) for phrase in firsts_by_key.values()
    }
    first_phrases = dict.fromkeys(first_phrase_patterns)
    first_media = dict.fromkeys(("voice_notes", "photos", "stickers"))
    monthly_phrases = defaultdict(Counter)
    ritual_patterns = {
        ritual: re.compile("|".join(_phrase_pattern(phrase) for phrase in phrases))
        for ritual, phrases in RITUAL_PHRASES.items()
    }
    rituals = {
        ritual: {sender: {"occurrences": 0, "first_timestamp": None} for sender in senders}
        for ritual in ritual_patterns
    }
    previous_time = None
    previous_sender = None
    session_start = None
    session_gap_seconds = session_gap_hours * 3600

    for source_line, timestamp, sender, message in connection.execute(
        """
        SELECT source_line, timestamp, sender, text
        FROM messages WHERE export_id = ? ORDER BY timestamp, source_line
        """,
        (export_id,),
    ):
        current_time = datetime.fromisoformat(timestamp)
        gap_seconds = (
            (current_time - previous_time).total_seconds() if previous_time is not None else None
        )
        if gap_seconds is None or gap_seconds >= session_gap_seconds:
            session_start = timestamp
            session_lengths.append(0)
        elif sender != previous_sender:
            reply_times[sender].append(int(gap_seconds))

        session_lengths[-1] += 1
        if session_lengths[-1] > longest_session["message_count"]:
            longest_session = {
                "message_count": session_lengths[-1],
                "start_timestamp": session_start,
                "end_timestamp": timestamp,
            }
        previous_time = current_time
        previous_sender = sender

        media_kind, text = _media_details(message)
        month = timestamp[:7]
        location = {"timestamp": timestamp, "sender": sender, "source_line": source_line}
        if media_kind is not None:
            media_totals[media_kind] += 1
            monthly_media[month][media_kind] += 1
            if media_kind in first_media and first_media[media_kind] is None:
                first_media[media_kind] = location

        emoji_counts = Counter(
            match[0].replace("\ufe0f", "") for match in EMOJI.finditer(text)
        )
        emoji_by_sender[sender].update(emoji_counts)
        monthly_emoji[month].update(emoji_counts)

        folded_text = normalize("NFC", text.casefold())
        for phrase, pattern in first_phrase_patterns.items():
            occurrences = sum(1 for _ in pattern.finditer(folded_text))
            if occurrences:
                if first_phrases[phrase] is None:
                    first_phrases[phrase] = location
                if phrase in saved_phrases:
                    monthly_phrases[month][phrase] += occurrences

        for ritual, pattern in ritual_patterns.items():
            occurrences = sum(1 for _ in pattern.finditer(folded_text))
            if occurrences:
                entry = rituals[ritual][sender]
                entry["occurrences"] += occurrences
                if entry["first_timestamp"] is None:
                    entry["first_timestamp"] = timestamp

    shared_emoji = Counter()
    if len(senders) == 2:
        first_counts, second_counts = emoji_by_sender.values()
        for emoji in first_counts.keys() & second_counts.keys():
            shared_emoji[emoji] = first_counts[emoji] + second_counts[emoji]

    monthly_recaps = {}
    for month, sender_counts in monthly_totals.items():
        top_emoji = _top_counts(monthly_emoji[month], "emoji")
        top_phrase = _top_counts(monthly_phrases[month], "phrase")
        monthly_recaps[month] = {
            "total_messages": sum(sender_counts.values()),
            "busiest_day": monthly_peaks.get(month),
            "favorite_emoji": top_emoji[0] if top_emoji else None,
            "top_saved_phrase": top_phrase[0] if top_phrase else None,
            "media_shared": {kind: monthly_media[month][kind] for kind in media_totals},
        }

    return {
        "reply_times": {
            sender: {
                "reply_count": len(times),
                "median_seconds": median(times) if times else None,
            }
            for sender, times in reply_times.items()
        },
        "conversation_sessions": {
            "session_gap_hours": session_gap_hours,
            "session_count": len(session_lengths),
            "median_messages": median(session_lengths),
            "longest_session": longest_session,
        },
        "ritual_phrases": rituals,
        "media_shared": media_totals,
        "emoji_favorites": {
            "by_sender": {
                sender: _top_counts(counts, "emoji") for sender, counts in emoji_by_sender.items()
            },
            "shared": _top_counts(shared_emoji, "emoji"),
        },
        "conversation_firsts": {"phrases": first_phrases, "media": first_media},
        "monthly_recaps": monthly_recaps,
    }


def _summarize_activity(
    connection: sqlite3.Connection, export_id: str, session_gap_hours: int = DEFAULT_SESSION_GAP_HOURS
) -> dict:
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
    monthly_peaks = {}
    for offset in range(calendar_days):
        day = first_day + timedelta(days=offset)
        day_key = day.isoformat()
        counts = counts_by_day.get(day_key, {})
        by_sender = {sender: counts.get(sender, 0) for sender in senders}
        daily[day_key] = by_sender
        week_start = day - timedelta(days=day.weekday())
        weekly[week_start.isoformat()].update(by_sender)
        month = day_key[:7]
        monthly[month].update(by_sender)
        day_total = sum(counts.values())
        if day_total and day_total > monthly_peaks.get(month, {}).get("message_count", 0):
            monthly_peaks[month] = {"date": day_key, "message_count": day_total}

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
        "busiest_week": _busiest_week(daily),
        **_conversation_metrics(
            connection, export_id, senders, session_gap_hours, monthly, monthly_peaks
        ),
        "weekday_hour_counts": weekday_hour_counts,  # Monday first, midnight first
        "daily": daily,
        "weekly": weekly,
        "monthly": monthly,
    }


def _phrase_key(phrase: str) -> str:
    return " ".join(normalize("NFC", phrase.casefold()).split())


def _phrase_pattern(query: str) -> str:
    folded_query = _phrase_key(query)
    # Treat the phrase literally, with flexible whitespace between its words.
    pattern = r"\s+".join(re.escape(part) for part in folded_query.split())
    if re.match(r"\w", folded_query[0]):
        pattern = r"(?<!\w)" + pattern
    if re.match(r"\w", folded_query[-1]):
        pattern += r"(?!\w)"
    return pattern


def _search_messages(connection: sqlite3.Connection, export_id: str, query: str) -> dict:
    search_pattern = re.compile(_phrase_pattern(query))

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
    for phrase in _saved_phrase_names(connection, export_id):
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
    session_gap_hours: int = DEFAULT_SESSION_GAP_HOURS,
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
    if session_gap_hours < 1:
        raise ValueError("Session gap must be at least one hour.")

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
        return _summarize_activity(connection, export_id, session_gap_hours) if include_summary else None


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
    parser.add_argument(
        "--session-gap-hours",
        type=int,
        default=DEFAULT_SESSION_GAP_HOURS,
        help="Minimum idle hours between conversations in the summary. Defaults to 6.",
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
            session_gap_hours=args.session_gap_hours,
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
