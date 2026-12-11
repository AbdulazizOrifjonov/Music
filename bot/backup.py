"""Bazaning zaxira nusxasi: python -m bot.backup

Bot ishlab turganda ham xavfsiz: SQLite'ning o'z "backup" usuli ishlatiladi.
Nusxalar data/backups/ papkasiga yoziladi, eng yangi KEEP tasi qoladi.
"""

from __future__ import annotations

import sqlite3
from datetime import UTC, datetime
from pathlib import Path

KEEP = 14  # kuniga bitta nusxa bo'lsa — oxirgi ikki hafta


def make_backup(db_path: Path, keep: int = KEEP, now: datetime | None = None) -> Path:
    if not db_path.exists():
        raise SystemExit(f"Baza topilmadi: {db_path}")
    folder = db_path.parent / "backups"
    folder.mkdir(exist_ok=True)
    target = folder / f"bot-{(now or datetime.now(UTC)):%Y-%m-%d_%H%M}.db"
    source = sqlite3.connect(db_path)
    copy = sqlite3.connect(target)
    try:
        source.backup(copy)
    finally:
        copy.close()
        source.close()
    for old in sorted(folder.glob("bot-*.db"))[:-keep]:  # nomida sana bor: tartib = vaqt tartibi
        old.unlink()
    return target


def main() -> None:
    from bot.config import load_settings

    path = make_backup(load_settings().db_path)
    print(f"Zaxira nusxa tayyor: {path}")


if __name__ == "__main__":
    main()
