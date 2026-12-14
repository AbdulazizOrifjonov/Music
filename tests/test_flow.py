"""Bot bilan "suhbat": /start, til tanlash, menyu, sozlamalar, xatolar."""

from __future__ import annotations

from aiogram.methods import AnswerCallbackQuery, DeleteMessage, EditMessageText, SendMessage
from aiogram.types import Chat, InlineKeyboardMarkup, ReplyKeyboardRemove

from bot.keyboards import MENU_VERSION, LangCb, NavCb
from bot.texts import t
from tests.conftest import USER_ID


async def choose(tg, code: str = "uz") -> None:
    await tg.send("/start")
    await tg.press(LangCb(code=code).pack())


async def test_first_start_asks_language(tg, db):
    await tg.send("/start")
    [msg] = tg.calls
    assert isinstance(msg, SendMessage)
    assert msg.text == t(None, "choose_lang")
    assert isinstance(msg.reply_markup, InlineKeyboardMarkup)
    data = [b.callback_data for row in msg.reply_markup.inline_keyboard for b in row]
    assert data == ["lang:uz", "lang:ru", "lang:en"]
    assert (await db.get_user(USER_ID)).lang is None


async def test_choosing_language_shows_welcome_without_menu(tg, db):
    await choose(tg, "uz")
    kinds = [type(c) for c in tg.calls]
    assert AnswerCallbackQuery in kinds  # tugmaga javob qaytdi
    assert DeleteMessage in kinds  # til oynasi yopildi
    welcome = tg.calls[-1]
    assert isinstance(welcome, SendMessage) and welcome.text == t("uz", "welcome")
    assert isinstance(welcome.reply_markup, ReplyKeyboardRemove)  # pastki menyu yo'q
    assert (await db.get_user(USER_ID)).lang == "uz"


async def test_settings_command(tg):
    await choose(tg)
    await tg.send("/settings")
    assert "O'zbekcha" in tg.sent_texts()[0]


async def test_returning_user_gets_menu_right_away(tg):
    await choose(tg)
    await tg.send("/start")
    assert tg.sent_texts() == [t("uz", "welcome")]


async def test_menu_buttons_uz(tg):
    await choose(tg, "uz")
    cases = {
        "❓ Yordam": t("uz", "help"),
        "📥 Yuklash": t("uz", "download_hint"),
        "🎵 Qo'shiq topish": t("uz", "music_ask"),
        "⏰ Eslatmalarim": t("uz", "menu_updated"),  # eski menyudagi tugma
        "/help": t("uz", "help"),
    }
    for button, expected in cases.items():
        await tg.send(button)
        assert tg.sent_texts() == [expected], button


async def test_russian_language(tg):
    await choose(tg, "ru")
    assert tg.sent_texts() == [t("ru", "welcome")]
    await tg.send("❓ Помощь")
    assert tg.sent_texts() == [t("ru", "help")]


async def test_english_language(tg, db):
    await choose(tg, "en")
    assert tg.sent_texts() == [t("en", "welcome")]
    assert (await db.get_user(USER_ID)).lang == "en"
    await tg.send("❓ Help")
    assert tg.sent_texts() == [t("en", "help")]
    await tg.send("/settings")
    assert "English" in tg.sent_texts()[0]


async def test_settings_change_language(tg, db):
    await choose(tg, "uz")
    await tg.send("⚙️ Sozlamalar")
    assert "O'zbekcha" in tg.sent_texts()[0]

    await tg.press(NavCb(action="lang").pack())
    edit = next(c for c in tg.calls if isinstance(c, EditMessageText))
    assert edit.text == t("uz", "choose_lang")
    back = [b.text for row in edit.reply_markup.inline_keyboard for b in row]
    assert "⬅️ Orqaga" in back

    await tg.press(LangCb(code="ru").pack())
    assert tg.sent_texts() == [t("ru", "lang_changed")]
    assert (await db.get_user(USER_ID)).lang == "ru"


async def test_back_button_closes_window(tg):
    await choose(tg)
    await tg.press(NavCb(action="close").pack())
    kinds = [type(c) for c in tg.calls]
    assert kinds == [AnswerCallbackQuery, DeleteMessage]


async def test_plain_text_is_searched_right_away(tg):
    await tg.send("salom")  # til hali tanlanmagan
    assert tg.sent_texts() == [t(None, "choose_lang")]
    await tg.press(LangCb(code="uz").pack())
    await tg.send("salom")  # bitta so'z ham darhol qidiriladi
    [msg] = tg.calls
    assert msg.text.startswith("🔍 <b>salom</b>")
    assert msg.reply_parameters.message_id == tg.last_user_message.message_id  # xabarga javob bo'lib keladi
    await tg.send("qora ko'zlaring meni aqldan ozdirdi")  # tugma bosmasdan darhol qidiriladi
    assert tg.youtube.queries == ["salom", "qora ko'zlaring meni aqldan ozdirdi"]


async def test_unknown_command(tg):
    await choose(tg)
    await tg.send("/nimadir")
    assert tg.sent_texts() == [t("uz", "unknown")]


async def test_old_button_is_always_answered(tg):
    await choose(tg)
    await tg.press("eski:tugma")
    [answer] = tg.calls
    assert isinstance(answer, AnswerCallbackQuery)
    assert answer.show_alert is True and answer.text == t("uz", "button_expired")


async def test_group_messages_are_ignored(tg, db):
    await tg.send("/start", chat=Chat(id=-100123, type="supergroup"))
    assert tg.calls == []
    assert await db.get_user(USER_ID) is None


async def test_banned_user_is_ignored(tg, db):
    await choose(tg)
    await db.conn.execute("UPDATE users SET is_banned = 1 WHERE id = ?", (USER_ID,))
    await db.conn.commit()
    await tg.send("/start")
    assert tg.calls == []


async def test_my_id(tg):
    await choose(tg)
    await tg.send("/id")
    assert tg.sent_texts() == [t("uz", "your_id", id=USER_ID)]


async def test_error_gives_friendly_message_and_bot_keeps_working(tg, db, monkeypatch):
    await tg.send("/start")

    async def broken(*args, **kwargs):
        raise RuntimeError("baza buzildi")

    monkeypatch.setattr(db, "set_lang", broken)
    await tg.press(LangCb(code="uz").pack())
    assert any(isinstance(c, AnswerCallbackQuery) for c in tg.calls)
    assert tg.sent_texts() == [t(None, "error")]  # texnik matn emas, sodda xabar

    monkeypatch.undo()
    await tg.press(LangCb(code="uz").pack())
    assert tg.sent_texts() == [t("uz", "welcome")]


def test_callback_data_fits_64_bytes():
    for data in (LangCb(code="uz").pack(), NavCb(action="close").pack(), NavCb(action="lang").pack()):
        assert len(data.encode()) <= 64


async def test_old_bottom_menu_is_replaced_once(tg, db):
    await choose(tg)
    await db.set_menu(USER_ID, 2)  # foydalanuvchida hali eski pastki menyu turibdi
    await tg.send("❓ Yordam")
    first, second = tg.calls
    assert first.text == t("uz", "menu_updated")
    assert isinstance(first.reply_markup, ReplyKeyboardRemove)  # pastki menyu olib tashlandi
    assert second.text == t("uz", "help")
    assert (await db.get_user(USER_ID)).menu == MENU_VERSION

    await tg.send("❓ Yordam")  # ikkinchi marta yana yuborilmaydi
    [only] = tg.calls
    assert only.text == t("uz", "help")


async def test_new_user_gets_no_extra_menu_message(tg, db):
    await choose(tg)
    assert (await db.get_user(USER_ID)).menu == MENU_VERSION
    await tg.send("❓ Yordam")
    assert [c.text for c in tg.calls] == [t("uz", "help")]
