import argparse
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Import a local WhatsApp text export into SQLite."
    )
    parser.add_argument("export", type=Path, help="Path to the WhatsApp .txt export.")
    parser.add_argument("--db", type=Path, required=True, help="Path to the SQLite database.")
    args = parser.parse_args()

    print(f"WhatsApp export: {args.export}")
    print(f"SQLite destination: {args.db}")


if __name__ == "__main__":
    main()
