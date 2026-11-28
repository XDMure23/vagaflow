"""Import a private JSONL snapshot produced from the connected Outlook tool.

Usage: .venv/Scripts/python.exe scripts/import_outlook_snapshot.py data/snapshot.jsonl
"""

from __future__ import annotations

import argparse
from pathlib import Path

from agent.config import load_settings
from agent.db import Database
from agent.mail_audit import import_snapshot


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("snapshot", type=Path)
    args = parser.parse_args()
    settings = load_settings()
    result = import_snapshot(Database(settings.db_file), args.snapshot)
    for key, value in result.items():
        print(f"{key}: {value}")


if __name__ == "__main__":
    main()
