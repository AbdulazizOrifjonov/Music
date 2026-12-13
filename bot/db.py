"""SQLite baza: jadvallar va so'rovlar."""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import aiosqlite

# Bazaning tuzilishi qadamma-qadam o'zgaradi. Yangi bosqichda ro'yxat OXIRIGA
# yangi qadam qo'shiladi; eskilari hech qachon o'zgartirilmaydi.
# Qaysi qadam bajarilgani bazaning "user_version" raqamida saqlanadi.
MIGRATIONS: list[str] = [
    # 1-qadam: foydalanuvchilar
    """
    CREATE TABLE users (
        id         INTEGER PRIMARY KEY,                 -- Telegram ID
        lang       TEXT,                                -- NULL: hali til tanlamagan
        tz         TEXT    NOT NULL,                    -- vaqt mintaqasi
        is_banned  INTEGER NOT NULL DEFAULT 0,
        created_at TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
    );
    """,
    # 2-qadam: linklar. Tugmaga (64 bayt chegarasi) link o'rniga uning qisqa ID raqami yoziladi.
    """
    CREATE TABLE links (
        id         INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id    INTEGER NOT NULL,
        url        TEXT    NOT NULL,
        title      TEXT,
        created_at TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
    );
    """,
    # 3-qadam: kesh. Bir xil link + sifat qayta so'ralsa, Telegram'dagi file_id bilan yuboriladi.
    """
    CREATE TABLE media_cache (
        key        TEXT PRIMARY KEY,                    -- tozalangan link | sifat
        title      TEXT,
        items      TEXT NOT NULL,                       -- JSON: [{"kind": "video", "file_id": ...}]
        created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
    );
    """,
    # 4-qadam: eslatmalar. Kun va soat foydalanuvchi vaqtida, xabar ketadigan vaqt (remind_at) — UTC'da.
    """
    CREATE TABLE reminders (
        id         INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id    INTEGER NOT NULL,
        title      TEXT    NOT NULL,
        day        TEXT,                                -- 'YYYY-MM-DD'; NULL — hali so'ralmagan
        clock      TEXT,                                -- 'HH:MM'; NULL — hali so'ralmagan
        ampm       INTEGER NOT NULL DEFAULT 0,          -- 1: "6 da" — 06:00 mi, 18:00 mi, so'rash kerak
        repeat     TEXT    NOT NULL DEFAULT 'none',     -- none | daily | weekly
        lead_min   INTEGER NOT NULL DEFAULT 0,          -- necha daqiqa oldin eslatish
        status     TEXT    NOT NULL DEFAULT 'draft',    -- draft: tasdiqlanmagan; active: rejada
        replaces   INTEGER,                             -- tahrir: saqlanganda shu eslatmaning o'rniga o'tadi
        remind_at  TEXT,                                -- UTC: keyingi xabar vaqti (faqat active)
        sent       INTEGER NOT NULL DEFAULT 0,          -- shu safar necha marta yuborildi
        created_at TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
    );
    CREATE INDEX reminders_due ON reminders (status, remind_at);
    CREATE INDEX reminders_user ON reminders (user_id, status);
    """,
    # Eslatmalar olib tashlandi (2026-12-09): ularning jadvali ham o'chiriladi.
    """
    DROP TABLE IF EXISTS reminders;
    """,
    # Foydalanuvchida qaysi pastki menyu turgani: eskisi bo'lsa, bot yangisini o'zi yuboradi.
    """
    ALTER TABLE users ADD COLUMN menu INTEGER NOT NULL DEFAULT 0;
    """,
    # Bir ish bir marta: topilgan qo'shiq (video fayli bo'yicha) va qidiruv natijalari. Bot qayta yoqilsa ham turadi.
    """
    CREATE TABLE result_cache (
        key        TEXT PRIMARY KEY,                    -- masalan "song|<file_unique_id>", "search|parvona"
        data       TEXT NOT NULL,                       -- JSON
        saved_at   REAL NOT NULL                        -- unix vaqt (soniya)
    );
    """,
]

@dataclass(slots=True)
class UserRecord:
    id: int
    lang: str | None
    tz: str
    is_banned: bool
    menu: int = 0  # foydalanuvchiga yuborilgan pastki menyu versiyasi


class Database:
    def __init__(self, path: str | Path, clock: Callable[[], float] = time.time) -> None:
        self.path = Path(path)
        self._conn: aiosqlite.Connection | None = None
        self._clock = clock

    @property
    def conn(self) -> aiosqlite.Connection:
        if self._conn is None:
            raise RuntimeError("Baza ochilmagan: avval connect() ni chaqiring")
        return self._conn

    async def connect(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = await aiosqlite.connect(self.path)
        self._conn.row_factory = aiosqlite.Row
        await self._conn.execute("PRAGMA journal_mode=WAL")
        await self._conn.execute("PRAGMA foreign_keys=ON")
        # WAL bilan NORMAL yetarli (to'liq quvvatdan tezroq yozadi, elektr uzilsa ham baza buzilmaydi).
        await self._conn.execute("PRAGMA synchronous=NORMAL")
        await self._conn.execute("PRAGMA cache_size=-16000")  # 16 MB kesh: kesh so'rovlari xotiradan
        await self._conn.execute("PRAGMA temp_store=MEMORY")
        await self._migrate()

    async def close(self) -> None:
        if self._conn is not None:
            await self._conn.close()
            self._conn = None

    async def _migrate(self) -> None:
        async with self.conn.execute("PRAGMA user_version") as cur:
            (version,) = await cur.fetchone()
        for number, sql in enumerate(MIGRATIONS[version:], start=version + 1):
            # Har bir qadam bitta tranzaksiyada: yo to'liq bajariladi, yo umuman yo'q.
            await self.conn.executescript(f"BEGIN;\n{sql}\nPRAGMA user_version = {number};\nCOMMIT;")

    # --- foydalanuvchilar ---

    async def get_user(self, user_id: int) -> UserRecord | None:
        async with self.conn.execute(
            "SELECT id, lang, tz, is_banned, menu FROM users WHERE id = ?", (user_id,)
        ) as cur:
            row = await cur.fetchone()
        if row is None:
            return None
        return UserRecord(id=row["id"], lang=row["lang"], tz=row["tz"], is_banned=bool(row["is_banned"]),
                          menu=row["menu"])

    async def get_or_create_user(self, user_id: int, tz: str, menu: int = 0) -> UserRecord:
        user = await self.get_user(user_id)
        if user is None:
            await self.conn.execute(
                "INSERT OR IGNORE INTO users (id, tz, menu) VALUES (?, ?, ?)", (user_id, tz, menu))
            await self.conn.commit()
            user = await self.get_user(user_id)
            assert user is not None
        return user

    async def set_menu(self, user_id: int, menu: int) -> None:
        await self.conn.execute("UPDATE users SET menu = ? WHERE id = ?", (menu, user_id))
        await self.conn.commit()

    async def set_lang(self, user_id: int, lang: str) -> None:
        await self.conn.execute("UPDATE users SET lang = ? WHERE id = ?", (lang, user_id))
        await self.conn.commit()

    # --- kesh ---

    async def get_cached(self, key: str) -> tuple[str | None, list[dict[str, Any]]] | None:
        async with self.conn.execute("SELECT title, items FROM media_cache WHERE key = ?", (key,)) as cur:
            row = await cur.fetchone()
        return None if row is None else (row["title"], json.loads(row["items"]))

    async def set_cached(self, key: str, title: str | None, items: list[dict[str, Any]]) -> None:
        await self.conn.execute(
            "INSERT OR REPLACE INTO media_cache (key, title, items) VALUES (?, ?, ?)",
            (key, title, json.dumps(items)),
        )
        await self.conn.commit()

    async def delete_cached(self, key: str) -> None:
        await self.conn.execute("DELETE FROM media_cache WHERE key = ?", (key,))
        await self.conn.commit()

    # --- natijalar keshi (qo'shiq, qidiruv) ---

    async def get_result(self, key: str) -> tuple[Any, float] | None:
        """(ma'lumot, necha soniya oldin saqlangan) yoki None. Eskirganini chaqiruvchi o'zi hal qiladi."""
        async with self.conn.execute("SELECT data, saved_at FROM result_cache WHERE key = ?", (key,)) as cur:
            row = await cur.fetchone()
        return None if row is None else (json.loads(row["data"]), max(0.0, self._clock() - row["saved_at"]))

    async def delete_result(self, key: str) -> None:
        await self.conn.execute("DELETE FROM result_cache WHERE key = ?", (key,))
        await self.conn.commit()

    async def set_result(self, key: str, data: Any) -> None:
        await self.conn.execute(
            "INSERT OR REPLACE INTO result_cache (key, data, saved_at) VALUES (?, ?, ?)",
            (key, json.dumps(data, ensure_ascii=False), self._clock()),
        )
        await self.conn.commit()

