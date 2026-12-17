from pathlib import Path


def message() -> str:
    return Path("message.txt").read_text(encoding="utf-8").strip()
