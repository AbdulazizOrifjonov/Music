"""SQLite baza: jadvallar va so'rovlar."""

from __future__ import annotations

import json
import time
from collections.abc import Callable, Collection
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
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
    # 8-qadam: adminlar va foydalanish statistikasi (ilovalar, musiqa, faol foydalanuvchilar).
    """
    ALTER TABLE users ADD COLUMN last_seen REAL NOT NULL DEFAULT 0;
    CREATE TABLE admins (
        user_id    INTEGER PRIMARY KEY,
        added_by   INTEGER,
        created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
    );
    CREATE TABLE usage_events (
        id         INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id    INTEGER NOT NULL,
        kind       TEXT NOT NULL,
        site       TEXT,
        created_at REAL NOT NULL
    );
    CREATE INDEX usage_events_time ON usage_events (created_at);
    CREATE INDEX usage_events_kind_site ON usage_events (kind, site);
    """,
    # 9-qadam: kunlik foydalanuvchilar faolligi (DAU / kunlik o'sish grafigi uchun).
    """
    CREATE TABLE daily_activity (
        user_id INTEGER NOT NULL,
        day     TEXT    NOT NULL,
        PRIMARY KEY (user_id, day)
    );
    CREATE INDEX daily_activity_day ON daily_activity (day);
    INSERT OR IGNORE INTO daily_activity (user_id, day)
    SELECT id, date(last_seen, 'unixepoch', '+5 hours')
    FROM users WHERE last_seen > 0;
    """,
]

@dataclass(slots=True)
class UserRecord:
    id: int
    lang: str | None
    tz: str
    is_banned: bool
    menu: int = 0  # foydalanuvchiga yuborilgan pastki menyu versiyasi
    last_seen: float = 0.0


@dataclass(slots=True)
class AdminStats:
    total_users: int
    new_24h: int
    active_24h: int
    active_7d: int
    langs: dict[str, int]
    total_downloads: int
    downloads_24h: int
    by_site: list[tuple[str, int]]
    by_site_24h: dict[str, int]
    music_counts: dict[str, int]
    music_24h: int
    extra_admins: int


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
            "SELECT id, lang, tz, is_banned, menu, last_seen FROM users WHERE id = ?", (user_id,)
        ) as cur:
            row = await cur.fetchone()
        if row is None:
            return None
        return UserRecord(id=row["id"], lang=row["lang"], tz=row["tz"], is_banned=bool(row["is_banned"]),
                          menu=row["menu"], last_seen=float(row["last_seen"] or 0.0))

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

    async def touch_user(self, user_id: int, ts: float | None = None) -> None:
        now = self._clock() if ts is None else ts
        await self.conn.execute("UPDATE users SET last_seen = ? WHERE id = ?", (now, user_id))
        await self.conn.execute(
            "INSERT OR IGNORE INTO daily_activity (user_id, day) VALUES (?, date(?, 'unixepoch', '+5 hours'))",
            (user_id, now),
        )
        await self.conn.commit()

    # --- adminlar ---

    async def is_admin(self, user_id: int, owner_id: int | Collection[int] | None) -> bool:
        if owner_id is not None:
            if isinstance(owner_id, int):
                if user_id == owner_id:
                    return True
            elif user_id in owner_id:
                return True
        async with self.conn.execute("SELECT 1 FROM admins WHERE user_id = ?", (user_id,)) as cur:
            return await cur.fetchone() is not None

    async def list_admins(self) -> list[int]:
        async with self.conn.execute("SELECT user_id FROM admins ORDER BY created_at ASC, user_id ASC") as cur:
            return [int(row["user_id"]) for row in await cur.fetchall()]

    async def add_admin(self, user_id: int, added_by: int | None = None) -> bool:
        cur = await self.conn.execute(
            "INSERT OR IGNORE INTO admins (user_id, added_by) VALUES (?, ?)", (user_id, added_by)
        )
        await self.conn.commit()
        return cur.rowcount > 0

    async def remove_admin(self, user_id: int) -> bool:
        cur = await self.conn.execute("DELETE FROM admins WHERE user_id = ?", (user_id,))
        await self.conn.commit()
        return cur.rowcount > 0

    # --- statistika ---

    async def log_event(self, user_id: int, kind: str, site: str | None = None) -> None:
        now = self._clock()
        await self.conn.execute(
            "INSERT INTO usage_events (user_id, kind, site, created_at) VALUES (?, ?, ?, ?)",
            (user_id, kind, site, now),
        )
        await self.conn.execute(
            "INSERT OR IGNORE INTO daily_activity (user_id, day) VALUES (?, date(?, 'unixepoch', '+5 hours'))",
            (user_id, now),
        )
        await self.conn.commit()

    async def daily_stats(self, days: int = 14) -> list[dict[str, Any]]:
        """Oxirgi N kunlik faol, yangi foydalanuvchilar va yuklash/musiqa ko'rsatkichlari (UTC+5)."""
        tz = timezone(timedelta(hours=5))
        today = datetime.fromtimestamp(self._clock(), tz=tz).date()
        count = max(1, days)
        start_day = today - timedelta(days=count - 1)
        start_iso = start_day.isoformat()
        start_ts = datetime.combine(start_day, datetime.min.time(), tzinfo=tz).timestamp()

        async with self.conn.execute(
            "SELECT date(created_at, '+5 hours') AS day, COUNT(*) AS c "
            "FROM users WHERE date(created_at, '+5 hours') >= ? GROUP BY day",
            (start_iso,),
        ) as cur:
            new_by_day = {str(r["day"]): int(r["c"]) for r in await cur.fetchall()}

        async with self.conn.execute(
            "SELECT day, COUNT(*) AS c FROM daily_activity WHERE day >= ? GROUP BY day",
            (start_iso,),
        ) as cur:
            active_by_day = {str(r["day"]): int(r["c"]) for r in await cur.fetchall()}

        async with self.conn.execute(
            "SELECT date(created_at, 'unixepoch', '+5 hours') AS day, "
            "SUM(CASE WHEN kind = 'download' THEN 1 ELSE 0 END) AS dl, "
            "SUM(CASE WHEN kind != 'download' THEN 1 ELSE 0 END) AS mus "
            "FROM usage_events WHERE created_at >= ? GROUP BY day",
            (start_ts,),
        ) as cur:
            events_by_day = {
                str(r["day"]): (int(r["dl"] or 0), int(r["mus"] or 0))
                for r in await cur.fetchall()
            }

        rows: list[dict[str, Any]] = []
        for offset in range(count):
            d = start_day + timedelta(days=offset)
            iso = d.isoformat()
            dl, mus = events_by_day.get(iso, (0, 0))
            rows.append({
                "date": iso,
                "label": d.strftime("%d.%m"),
                "active": active_by_day.get(iso, 0),
                "new": new_by_day.get(iso, 0),
                "downloads": dl,
                "music": mus,
            })
        return rows

    async def get_stats(self) -> AdminStats:
        now = self._clock()
        day_ago = now - 86_400
        week_ago = now - 7 * 86_400
        async with self.conn.execute(
            "SELECT COUNT(*) AS total, "
            "SUM(CASE WHEN last_seen >= ? THEN 1 ELSE 0 END) AS a24, "
            "SUM(CASE WHEN last_seen >= ? THEN 1 ELSE 0 END) AS a7 "
            "FROM users",
            (day_ago, week_ago),
        ) as cur:
            u = await cur.fetchone()
        async with self.conn.execute(
            "SELECT COUNT(*) FROM users WHERE created_at >= strftime('%Y-%m-%dT%H:%M:%SZ', ?, 'unixepoch')",
            (day_ago,),
        ) as cur:
            (new_24h,) = await cur.fetchone()
        async with self.conn.execute("SELECT COALESCE(lang, 'none') AS l, COUNT(*) AS c FROM users GROUP BY l") as cur:
            langs = {str(r["l"]): int(r["c"]) for r in await cur.fetchall()}
        async with self.conn.execute(
            "SELECT COALESCE(site, 'other') AS s, COUNT(*) AS total, "
            "SUM(CASE WHEN created_at >= ? THEN 1 ELSE 0 END) AS d24 "
            "FROM usage_events WHERE kind = 'download' GROUP BY s ORDER BY total DESC, s ASC",
            (day_ago,),
        ) as cur:
            site_rows = await cur.fetchall()
        by_site = [(str(r["s"]), int(r["total"])) for r in site_rows]
        by_site_24h = {str(r["s"]): int(r["d24"] or 0) for r in site_rows}
        total_downloads = sum(cnt for _, cnt in by_site)
        downloads_24h = sum(by_site_24h.values())
        async with self.conn.execute(
            "SELECT kind, COUNT(*) AS total, SUM(CASE WHEN created_at >= ? THEN 1 ELSE 0 END) AS d24 "
            "FROM usage_events WHERE kind != 'download' GROUP BY kind",
            (day_ago,),
        ) as cur:
            m_rows = await cur.fetchall()
        music_counts = {str(r["kind"]): int(r["total"]) for r in m_rows}
        music_24h = sum(int(r["d24"] or 0) for r in m_rows)
        async with self.conn.execute("SELECT COUNT(*) FROM admins") as cur:
            (extra_admins,) = await cur.fetchone()
        return AdminStats(
            total_users=int(u["total"] or 0),
            new_24h=int(new_24h or 0),
            active_24h=int(u["a24"] or 0),
            active_7d=int(u["a7"] or 0),
            langs=langs,
            total_downloads=total_downloads,
            downloads_24h=downloads_24h,
            by_site=by_site,
            by_site_24h=by_site_24h,
            music_counts=music_counts,
            music_24h=music_24h,
            extra_admins=int(extra_admins or 0),
        )

    async def recent_users(self, limit: int = 15) -> list[dict[str, Any]]:
        """Oxirgi faol foydalanuvchilar ro'yxati (Mini App statistika jadvali uchun)."""
        async with self.conn.execute(
            "SELECT id, lang, last_seen, created_at FROM users "
            "ORDER BY COALESCE(last_seen, 0) DESC, created_at DESC LIMIT ?",
            (limit,),
        ) as cur:
            return [
                {
                    "id": int(r["id"]),
                    "lang": r["lang"],
                    "last_seen": float(r["last_seen"]) if r["last_seen"] is not None else None,
                    "created_at": str(r["created_at"]),
                }
                for r in await cur.fetchall()
            ]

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

