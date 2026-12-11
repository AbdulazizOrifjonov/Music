from __future__ import annotations

import sqlite3
from datetime import UTC, datetime

import pytest

from bot.backup import make_backup


def make_db(path):
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE users (id INTEGER PRIMARY KEY)")
    con.execute("INSERT INTO users (id) VALUES (42)")
    con.commit()
    return con


def test_backup_copies_data_while_db_is_open(tmp_path):
    db = tmp_path / "bot.db"
    con = make_db(db)  # bot ishlab turibdi: ulanish ochiq
    try:
        copy = make_backup(db, now=datetime(2026, 12, 9, 22, 30, tzinfo=UTC))
    finally:
        con.close()
    assert copy == tmp_path / "backups" / "bot-2026-12-09_2230.db"
    check = sqlite3.connect(copy)
    try:
        assert check.execute("SELECT id FROM users").fetchall() == [(42,)]
    finally:
        check.close()


def test_only_newest_backups_are_kept(tmp_path):
    db = tmp_path / "bot.db"
    make_db(db).close()
    for day in (1, 2, 3, 4):
        make_backup(db, keep=2, now=datetime(2026, 12, day, tzinfo=UTC))
    names = sorted(p.name for p in (tmp_path / "backups").iterdir())
    assert names == ["bot-2026-12-03_0000.db", "bot-2026-12-04_0000.db"]


def test_missing_db_is_reported(tmp_path):
    with pytest.raises(SystemExit):
        make_backup(tmp_path / "yoq.db")
    assert not (tmp_path / "yoq.db").exists()  # bo'sh baza yaratilmadi
