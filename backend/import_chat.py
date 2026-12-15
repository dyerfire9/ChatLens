import argparse
import re
from dataclasses import dataclass, field
from pathlib import Path


TIMESTAMP = (
    r"(?P<date>[0-9]{1,4}(?P<separator>[/.-])[0-9]{1,2}(?P=separator)[0-9]{1,4}),?"
    r"\s+(?P<time>[0-9]{1,2}:[0-9]{2}(?::[0-9]{2})?(?:\s*[ap]\.?\s*m\.?)?)"
)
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


def parse_whatsapp_chat(text: str) -> list[ChatMessage]:
    """Extract messages in export order, keeping dates in their original format."""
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


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Import a local WhatsApp text export into SQLite."
    )
    parser.add_argument("export", type=Path, help="Path to the WhatsApp .txt export.")
    parser.add_argument("--db", type=Path, required=True, help="Path to the SQLite database.")
    args = parser.parse_args()

    try:
        export_text = args.export.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError:
        parser.exit(1, "The export is not valid UTF-8 text.\n")
    except OSError as error:
        parser.exit(1, f"Could not read the export at {args.export}: {error.strerror}.\n")

    messages = parse_whatsapp_chat(export_text)
    if not messages:
        parser.exit(1, "No WhatsApp messages found. Choose a WhatsApp text export.\n")

    print(f"WhatsApp export: {args.export}")
    print(f"SQLite destination: {args.db}")
    print(f"Messages parsed: {len(messages)}")


if __name__ == "__main__":
    main()
