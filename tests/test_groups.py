"""Guruh: bot faqat ruxsat etilgan saytlarning linkiga javob beradi, qolgan gaplarga aralashmaydi."""

from __future__ import annotations

from datetime import UTC, datetime

from aiogram.methods import SendMessage, SendVideo
from aiogram.types import Chat, ChatMemberLeft, ChatMemberMember, ChatMemberUpdated, User, Voice

from bot.texts import t
from tests.conftest import USER_ID

GROUP = Chat(id=-100555, type="supergroup", title="Do'stlar")
BOT = User(id=1, is_bot=True, first_name="Bot", username="TestBot")


async def test_link_in_a_group_is_downloaded_into_the_group(tg):
    await tg.send("Mana zo'r video https://vm.tiktok.com/ZM1/", chat=GROUP)  # botga hali /start bosilmagan
    [wait, video] = [c for c in tg.calls if isinstance(c, (SendMessage, SendVideo))]
    assert wait.chat_id == video.chat_id == GROUP.id
    assert wait.reply_parameters.message_id == tg.last_user_message.message_id  # ⏳ linkning o'ziga javob
    assert video.caption == t("uz", "video_caption", bot="@TestBot")


async def test_first_supported_link_is_used(tg):
    await tg.send("https://example.com/a va https://vm.tiktok.com/ZM1/", chat=GROUP)
    assert any(isinstance(c, SendVideo) for c in tg.calls)


async def test_group_chatter_is_left_alone(tg):
    await tg.send("salom hammaga", chat=GROUP)
    assert tg.calls == []
    await tg.send("https://example.com/x", chat=GROUP)  # boshqa sayt: "bu sayt yo'q" deb aralashmaydi
    assert tg.calls == []
    await tg.send("/start", chat=GROUP)
    assert tg.calls == []
    voice = tg.user_message(GROUP, voice=Voice(file_id="v", file_unique_id="v", duration=3))
    await tg._feed(message=voice)  # ovozli xabarlar — odamlarning gapi, Shazam'ga berilmaydi
    assert tg.calls == [] and tg.recognizer.calls == []


async def test_private_chat_is_unchanged(tg):
    await tg.send("/start")
    assert tg.calls  # shaxsiy chatda hammasi oldingidek


def added(old: str = "left") -> ChatMemberUpdated:
    member = ChatMemberLeft(user=BOT) if old == "left" else ChatMemberMember(user=BOT)
    return ChatMemberUpdated(chat=GROUP, from_user=User(id=USER_ID, is_bot=False, first_name="Abdulaziz"),
                             date=datetime.now(UTC), old_chat_member=member,
                             new_chat_member=ChatMemberMember(user=BOT))


async def test_bot_says_hello_when_added_and_asks_for_admin_if_blind(tg):
    await tg._feed(my_chat_member=added())
    [hello] = tg.calls
    assert hello.chat_id == GROUP.id
    assert hello.text.startswith(t("uz", "group_hello"))
    assert t("uz", "group_need_admin") in hello.text  # Group Privacy yoqilgan: linklarni ko'rmaydi


async def test_bot_that_sees_group_messages_does_not_ask_for_admin(tg):
    tg.session.can_read_groups = True  # BotFather'da Group Privacy o'chirilgan
    await tg._feed(my_chat_member=added())
    [hello] = tg.calls
    assert hello.text == t("uz", "group_hello")


async def test_no_second_hello_for_a_member(tg):
    await tg._feed(my_chat_member=added(old="member"))
    assert tg.calls == []
