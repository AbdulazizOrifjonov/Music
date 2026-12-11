from __future__ import annotations

from bot.db import MIGRATIONS, Database


async def test_migrations_applied(db):
    async with db.conn.execute("PRAGMA user_version") as cur:
        (version,) = await cur.fetchone()
    assert version == len(MIGRATIONS)


async def test_create_user_once(db):
    first = await db.get_or_create_user(7, "Asia/Tashkent")
    second = await db.get_or_create_user(7, "Europe/Moscow")
    assert first == second
    assert first.lang is None and first.tz == "Asia/Tashkent" and first.is_banned is False


async def test_data_survives_restart(tmp_path):
    path = tmp_path / "bot.db"
    db = Database(path)
    await db.connect()
    await db.get_or_create_user(7, "Asia/Tashkent")
    await db.set_lang(7, "ru")
    await db.close()

    db = Database(path)
    await db.connect()  # qayta ochilganda migratsiya ikkinchi marta ishlamaydi
    assert (await db.get_user(7)).lang == "ru"
    await db.close()


async def test_media_cache_roundtrip(db):
    assert await db.get_cached("k") is None
    items = [{"kind": "video", "file_id": "f1", "duration": 5, "width": 1, "height": 2}]
    await db.set_cached("k", "Sarlavha", items)
    assert await db.get_cached("k") == ("Sarlavha", items)
    await db.set_cached("k", "Yangi", [])  # qayta yozish — eskisining o'rniga
    assert await db.get_cached("k") == ("Yangi", [])
    await db.delete_cached("k")
    assert await db.get_cached("k") is None
