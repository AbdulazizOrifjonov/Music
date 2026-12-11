from __future__ import annotations

import string

from bot.texts import LANGS, t


def placeholders(text: str) -> set[str]:
    return {name for _, name, _, _ in string.Formatter().parse(text) if name}


def test_all_languages_have_same_keys():
    uz = LANGS["uz"]
    for code, table in LANGS.items():
        assert set(table) == set(uz), f"{code}: kalitlar mos emas"


def test_placeholders_match():
    for key, text in LANGS["uz"].items():
        for code, table in LANGS.items():
            assert placeholders(table[key]) == placeholders(text), f"{code}.{key}"


def test_menu_buttons_are_unique():
    # Bir xil matnli ikki tugma bo'lsa, bot ularni ajrata olmaydi.
    buttons = [table[k] for table in LANGS.values() for k in table if k.startswith("btn_")]
    by_key = {(code, k): table[k] for code, table in LANGS.items() for k in table if k.startswith("btn_")}
    for (code, key), text in by_key.items():
        others = [k for (c, k), v in by_key.items() if v == text and k != key]
        assert not others, f"{code}.{key} matni {others} bilan bir xil"
    assert all(buttons)


def test_fallback_to_uzbek():
    assert t("xx", "help") == LANGS["uz"]["help"]
    assert t(None, "help") == LANGS["uz"]["help"]
