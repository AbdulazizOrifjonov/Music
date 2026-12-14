"""🛡 Admin panel: statistika va adminlarni boshqarish testlari."""

from __future__ import annotations

from datetime import UTC, datetime

from aiogram.methods import AnswerCallbackQuery, EditMessageText, SendMessage
from aiogram.types import Chat, Message, MessageOriginHiddenUser, MessageOriginUser, User

from bot.keyboards import AdminCb
from bot.texts import t
from tests.conftest import USER_ID
from tests.test_flow import choose


def _buttons(markup) -> list[tuple[str, str | None]]:
    return [(b.text, b.callback_data) for row in markup.inline_keyboard for b in row]


def _as_message(sent: SendMessage, msg_id: int = 100) -> Message:
    return Message(
        message_id=msg_id,
        date=datetime.now(UTC),
        chat=Chat(id=sent.chat_id, type="private"),
        from_user=User(id=1, is_bot=True, first_name="Bot"),
        text=sent.text,
        reply_markup=sent.reply_markup,
    )


async def test_non_admin_cannot_open_admin_panel(tg):
    await choose(tg, "uz")
    await tg.send("/admin")
    assert tg.sent_texts() == [t("uz", "unknown")]

    tg.settings.admin_id = 999_999
    await tg.send("/admin")
    assert tg.sent_texts() == [t("uz", "unknown")]


async def test_owner_stats_show_users_platforms_and_music(tg, fake_dl):
    tg.settings.admin_id = USER_ID
    await choose(tg, "uz")

    await tg.send("https://www.instagram.com/reel/r1/")
    await tg.send("https://www.instagram.com/reel/r2/")
    await tg.send("https://www.youtube.com/watch?v=AAAAAAAAAA1")
    await tg.send("Parvona")
    search_msg = next(c for c in reversed(tg.calls) if isinstance(c, SendMessage))
    await tg.press("tr:a:AAAAAAAAAA1", window=_as_message(search_msg, msg_id=10))

    await tg.send("/admin")
    [msg] = [c for c in tg.calls if isinstance(c, SendMessage)]
    assert "Instagram" in msg.text and "<b>2</b> (67%" in msg.text
    assert "YouTube" in msg.text and "<b>1</b> (33%" in msg.text
    assert "<b>1</b>" in msg.text  # jami foydalanuvchilar
    assert msg.text.index("Instagram") < msg.text.index("YouTube")
    data = [cb for _, cb in _buttons(msg.reply_markup)]
    assert data == ["adm:stats:0", "adm:admins:0", "nav:close"]

    await tg.press(AdminCb(action="stats").pack(), window=_as_message(msg, msg_id=20))
    assert any(isinstance(c, AnswerCallbackQuery) for c in tg.calls)


async def test_owner_can_add_remove_and_delegate_admins(tg, db):
    tg.settings.admin_id = USER_ID
    await choose(tg, "uz")
    await db.get_or_create_user(2002, "Asia/Tashkent")
    await db.set_lang(2002, "en")

    await tg.send("/admin")
    panel = next(c for c in tg.calls if isinstance(c, SendMessage))
    panel_msg = _as_message(panel, msg_id=30)

    # Adminlar bo'limi -> Qo'shish
    await tg.press(AdminCb(action="admins").pack(), window=panel_msg)
    await tg.press(AdminCb(action="add").pack(), window=panel_msg)

    # Noto'g'ri matn: musiqa qidiruviga ketib qolmaydi
    await tg.send("salom")
    assert tg.youtube.queries == []
    assert tg.sent_texts() == [t("uz", "adm_bad_id")]

    # Yashirin forward ham rad etiladi
    hidden = tg.user_message(
        text="xabar",
        forward_origin=MessageOriginHiddenUser(date=datetime.now(UTC), sender_user_name="Sir"),
    )
    await tg._feed(message=hidden)
    assert tg.sent_texts() == [t("uz", "adm_bad_id")]

    # Raqamli ID bilan qo'shish (2002)
    await tg.send("2002")
    assert await db.is_admin(2002, tg.settings.admin_id)
    sent_to = [(c.chat_id, c.text) for c in tg.calls if isinstance(c, SendMessage)]
    assert (2002, t("en", "adm_granted")) in sent_to
    assert any(cid == USER_ID and "2002" in txt for cid, txt in sent_to)

    # Forward orqali qo'shish (3003)
    await tg.press(AdminCb(action="add").pack(), window=panel_msg)
    fwd = tg.user_message(
        text="hi",
        forward_origin=MessageOriginUser(
            date=datetime.now(UTC),
            sender_user=User(id=3003, is_bot=False, first_name="Ali"),
        ),
    )
    await tg._feed(message=fwd)
    assert await db.list_admins() == [2002, 3003]

    # Tayinlangan admin (2002) statistikani ko'ra oladi, lekin boshqa adminlarni o'zgartira olmaydi
    other = User(id=2002, is_bot=False, first_name="Sub")
    sub_cmd = Message(
        message_id=9001, date=datetime.now(UTC), chat=Chat(id=2002, type="private"),
        from_user=other, text="/admin",
    )
    await tg._feed(message=sub_cmd)
    sub_msg = next(c for c in reversed(tg.calls) if isinstance(c, SendMessage))
    assert "Admin Panel" in sub_msg.text
    assert [cb for _, cb in _buttons(sub_msg.reply_markup)] == ["adm:stats:0", "nav:close"]

    from aiogram.types import CallbackQuery
    await tg._feed(callback_query=CallbackQuery(
        id="adm-denied", from_user=other, chat_instance="ci",
        data=AdminCb(action="admins").pack(), message=_as_message(sub_msg, msg_id=9002),
    ))
    ans = next(c for c in tg.calls if isinstance(c, AnswerCallbackQuery))
    assert ans.show_alert is True and ans.text == t("en", "adm_only_owner")

    # Bosh admin 2002 ni o'chiradi -> endi /admin yopiq
    await tg.press(AdminCb(action="del", user_id=2002).pack(), window=panel_msg)
    assert await db.list_admins() == [3003]
    assert not await db.is_admin(2002, tg.settings.admin_id)
    assert any(isinstance(c, EditMessageText) for c in tg.calls)

    await tg._feed(message=sub_cmd)
    assert tg.sent_texts() == [t("en", "unknown")]


async def test_multiple_super_admins_both_have_full_access(tg, db):
    tg.settings.admin_ids = (1594150529, 7307638835)
    for idx, uid in enumerate((1594150529, 7307638835), start=1):
        await db.get_or_create_user(uid, "Asia/Tashkent")
        await db.set_lang(uid, "uz")
        await db.set_menu(uid, 3)
        actor = User(id=uid, is_bot=False, first_name=f"Super{idx}")
        cmd = Message(
            message_id=7000 + idx, date=datetime.now(UTC), chat=Chat(id=uid, type="private"),
            from_user=actor, text="/admin",
        )
        await tg._feed(message=cmd)
        panel = next(c for c in reversed(tg.calls) if isinstance(c, SendMessage))
        assert [cb for _, cb in _buttons(panel.reply_markup)] == ["adm:stats:0", "adm:admins:0", "nav:close"]

        from aiogram.types import CallbackQuery
        await tg._feed(callback_query=CallbackQuery(
            id=f"super-{idx}", from_user=actor, chat_instance="ci",
            data=AdminCb(action="admins").pack(), message=_as_message(panel, msg_id=8000 + idx),
        ))
        edited = next(c for c in tg.calls if isinstance(c, EditMessageText))
        assert "1594150529" in edited.text and "7307638835" in edited.text
        assert [cb for _, cb in _buttons(edited.reply_markup)] == ["adm:add:0", "adm:stats:0"]


async def test_admin_gets_shortcut_in_start_settings_and_menu(tg):
    from aiogram.methods import SetMyCommands
    tg.settings.admin_id = USER_ID
    await choose(tg, "uz")
    shortcut = next(c for c in reversed(tg.calls) if isinstance(c, SendMessage))
    assert shortcut.text == t("uz", "adm_btn_open")
    assert _buttons(shortcut.reply_markup) == [(t("uz", "adm_btn_open"), "adm:stats:0")]
    assert any(isinstance(c, SetMyCommands) and any(cmd.command == "admin" for cmd in c.commands) for c in tg.calls)

    await tg.send("/settings")
    [st_msg] = [c for c in tg.calls if isinstance(c, SendMessage)]
    assert "adm:stats:0" in [cb for _, cb in _buttons(st_msg.reply_markup)]

    await tg.press("adm:stats:0", window=_as_message(st_msg, msg_id=505))
    panel = next(c for c in tg.calls if isinstance(c, EditMessageText))
    assert "Admin panel" in panel.text
