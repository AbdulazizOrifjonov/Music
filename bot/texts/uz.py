"""O'zbekcha matnlar. HTML belgilari: <b>qalin</b>, <code>kod</code>."""

TEXTS: dict[str, str] = {
    # --- til ---
    "choose_lang": "🌐 Tilni tanlang\n🌐 Выберите язык\n🌐 Choose language",
    "lang_name": "O'zbekcha",
    "lang_changed": "✅ Til o'zgartirildi: O'zbekcha",
    # --- salom va menyu ---
    "welcome": (
        "Salom! Men shu ishlarni qilaman:\n\n"
        "📥 Link tashlang, video yoki rasmni yuklab beraman\n"
        "🎵 Ovoz, video yoki qo'shiq so'zlarini tashlang, qo'shiqni topaman\n\n"
        "Tugma bosish shart emas: shunchaki yuboring."
    ),
    # Eski pastki menyu tugmalari: chatda qolgan bo'lsa, bosilganda ham ishlaydi.
    "btn_download": "📥 Yuklash",
    "old_btn_reminders": "⏰ Eslatmalarim",  # eski menyudagi tugma (eslatmalar olib tashlangan)
    "menu_updated": (
        "✨ Bot yangilandi: tugmalar endi kerak emas.\n\n"
        "📥 Link tashlang — video yoki rasmni yuklab beraman.\n"
        "🎵 Ovoz, video yoki qo'shiq so'zlarini yuboring — qo'shiqni topaman."
    ),
    "btn_music": "🎵 Qo'shiq topish",
    "btn_settings": "⚙️ Sozlamalar",
    "btn_help": "❓ Yordam",
    "btn_back": "⬅️ Orqaga",
    "btn_cancel": "❌ Bekor qilish",
    "btn_change_lang": "🌐 Tilni o'zgartirish",
    # --- bo'limlar ---
    "download_hint": (
        "📥 Video yoki rasm linkini shu yerga tashlang.\n\n"
        "Saytlar: YouTube, Instagram, TikTok, Pinterest, Facebook, Snapchat."
    ),
    "coming_soon": "🚧 Bu imkoniyat hozir tayyorlanmoqda, tez orada ishlaydi.",
    # --- yuklash ---
    "checking": "🔎 Linkni tekshiryapman...",
    "downloading": "⏳",  # yolg'iz emoji — Telegram'da katta, harakatlanuvchi qum soat
    "video_caption": "{bot} orqali yuklab olindi 🚀📥",
    "btn_find_song": "🎵 Qo'shiqni yuklab olish",
    "btn_get_audio": "🎧 Audioni yuklab olish",
    "btn_add_group": "➕ Guruhga qo'shish",
    "in_progress": "⏳ Tayyorlanyapti, biroz kuting",
    "group_hello": "👋 Salom! Guruhga Instagram, YouTube, TikTok, Pinterest yoki Facebook linkini tashlang — videoni shu yerga yuklab beraman. Video ostidagi tugmalar bilan qo'shig'ini yoki ovozini ham olasiz.",
    "group_need_admin": "⚠️ Hozir guruhdagi linklarni ko'rmayapman. Meni guruhda admin qiling.",
    "too_many_queued": "📥 Ishlaringiz ko'p. Avval ular tugasin, keyin yana yuboring.",
    "bad_site": (
        "🚫 Bu saytdan yuklay olmayman.\n"
        "Qo'llab-quvvatlanadigan saytlar: YouTube, Instagram, TikTok, Pinterest, Facebook, Snapchat."
    ),
    "err_private": "🔒 Bu post yopiq yoki faqat akkauntga kirib ko'rish mumkin. Bunday postlarni yuklamayman.",
    "err_hidden": (
        "🔒 Instagram bu postni akkauntsiz ko'rsatmayapti: post yopiq, faqat akkaunt bilan ko'rinadi "
        "yoki o'chirilgan. Bot faqat hammaga ochiq postlarni yuklaydi."
    ),
    "err_blocked": "🚫 Bu sayt hozir yuklashga ruxsat bermadi, keyinroq urinib ko'ring.",
    "err_unreachable": "🚫 Bu sayt botning internetida ochilmayapti (internet provayderi yopgan bo'lishi mumkin). "
                       "Hozir yuklab bo'lmaydi.",
    "err_not_found": "🤷 Video topilmadi: o'chirilgan yoki link noto'g'ri. Linkni tekshirib, qayta yuboring.",
    "err_no_media": (
        "🖼 Bu postdan yuklab bo'lmadi: undagi rasmlar faqat akkauntga kirib ochiladi. "
        "Akkaunt bilan kirmayman, shuning uchun bunday postlarni yuklamayman."
    ),
    "err_live": "📡 Jonli efirni yuklab bo'lmaydi. Efir tugagach, qayta yuboring.",
    "err_playlist": "📃 Bu pleylist linki. Bitta videoning linkini yuboring.",
    "err_too_big": "📦 Video juda katta: bot {limit} MB gacha fayl yubora oladi. Qisqaroq video yuboring.",
    "too_big_audio": "📦 Video {limit} MB dan katta. Ovozini yuboryapman...",
    "err_timeout": "⌛ Yuklash juda uzoq davom etdi. Keyinroq qayta urinib ko'ring.",
    "err_failed": "😕 Bu linkdan video yuklab bo'lmadi. Linkni tekshirib, qayta urinib ko'ring.",
    "settings_title": "⚙️ <b>Sozlamalar</b>\n\n🌐 Til: {lang_name}",
    "help": (
        "❓ <b>Qanday foydalaniladi</b>\n\n"
        "📥 <b>Yuklash</b> — video yoki rasm linkini tashlang "
        "(YouTube, Instagram, TikTok, Pinterest, Facebook, Snapchat).\n"
        "🎵 <b>Qo'shiq topish</b> — ovozli xabar, audio yoki video yuboring. "
        "Yoki qo'shiqdan eslab qolgan 3–4 so'zni yozing.\n"
        "🌐 <b>Til</b> — /settings\n\n"
        "Tugma bosish shart emas: nima yuborsangiz, o'zim tushunaman."
    ),
    # --- qo'shiq topish va ovoz ajratish ---
    "music_ask": (
        "🎵 Qo'shiqni topish uchun yuboring:\n"
        "• ovozli xabar, audio yoki video (qo'shiq yangrayotgan 10–20 soniya)\n"
        "• yoki qo'shiqdan eslab qolgan 3–4 so'zni shu yerga yozing"
    ),
    "btn_youtube": "▶️ YouTube'da",
    "btn_video": "🎬 Video",
    "btn_lyrics": "📄 Matni",
    "song_lyrics_not_found": "😕 Bu qo'shiqning matni topilmadi.",
    "err_track": "😕 Bu qo'shiqni yuklab bo'lmadi. Ro'yxatdagi boshqa raqamni bosib ko'ring.",
    "err_track_too_big": "📦 Bu variant juda uzun yoki katta. Ro'yxatdagi boshqa raqamni bosib ko'ring.",
    "btn_google": "🔎 Google'da qidirish",
    "listening": "🔎 Qidiryapman...",
    "extracting": "🔊 Ovozini ajratyapman...",
    "searching": "🔎 Qidiryapman...",
    "song_title": "🎵 <b>{artist} — {title}</b>",
    "song_item": "{n}. {title}{duration}",
    "found_by": "{bot} orqali topildi 🚀",
    "song_not_found": (
        "😕 Bu yozuvda Shazam biladigan qo'shiq topilmadi.\n\n"
        "Ko'pincha sababi: videoda muallifning o'z ovozi yoki gap bor, yoki qo'shiq "
        "tezlashtirilgan/sekinlashtirilgan.\n\n"
        "Musiqa aniq eshitiladigan 10–20 soniyalik parcha yuboring "
        "yoki qo'shiq nomini yoxud bir qatorini yozing."
    ),
    "audio_ready": "🔊 Videoning ovozi\n\n{bot} orqali yuklab olindi 🚀📥",
    "err_file_too_big": (
        "📦 Fayl 20 MB dan katta: Telegram botlarga bundan kattasini bermaydi.\n"
        "Qisqaroq parcha yuboring (qo'shiq uchun 10–20 soniya yetadi)."
    ),
    "err_no_audio": "🔇 Bu videoda ovoz yo'q.",
    "err_bad_file": "😕 Bu faylni o'qib bo'lmadi. Boshqa fayl yuboring.",
    "err_media_timeout": "⌛ Fayl juda uzoq ishlandi. Qisqaroq parcha yuboring.",
    "err_tg_network": "📶 Faylni Telegram'dan olib bo'lmadi: internet juda sekin. Bir daqiqadan keyin qayta yuboring.",
    "shazam_busy": (
        "⏳ Shazam hozir band (tekin xizmatda daqiqalik chegara bor).\n\n"
        "1 daqiqadan keyin o'zim qayta urinaman: javob shu xabarga keladi. Boshqa link yuborsangiz ham bo'ladi."
    ),
    "shazam_gave_up": (
        "⚠️ Shazam bir necha daqiqadan beri javob bermayapti.\n\n"
        "Birozdan keyin qayta yuboring yoki qo'shiq nomini (yoxud bir qatorini) yozing: matndan darhol topaman."
    ),
    "song_by_name": "🔎 Shazam ovozdan aniq topolmadi. Fayl nomiga qarab topilganlari:",
    "track_replaced": "ℹ️ {bad}-variant yuklanmadi (YouTube bermadi), o'rniga {good}-variant yuborildi.",
    "err_recognizer": "⚠️ Qo'shiq aniqlash xizmati hozir javob bermadi. Birozdan keyin qayta urinib ko'ring.",
    "search_empty": "✍️ Qo'shiq nomini yoki ijrochisini yozing.",
    "search_head": "🔍 <b>{query}</b>",
    "too_many_searches": "✋ Juda tez yozyapsiz. Bir daqiqadan keyin qayta urinib ko'ring.",
    "first_page": "Bu birinchi sahifa",
    "no_more_results": "Boshqa natija yo'q",
    "btn_prev": "⬅️",
    "btn_close": "❌",
    "btn_next": "➡️",
    "lyrics_found": "🔎 <b>Topilgan qo'shiqlar:</b>",
    "lyrics_guessed": "🤖 <b>Taxmin</b> (sun'iy intellekt taxmini, aniq emas — eshitib tekshiring):",
    "lyrics_item": "{n}. <b>{title}</b> — {artist}{duration}",
    "lyrics_page": " · 📄 <a href=\"{url}\">Matni</a>",
    "lyrics_not_found": (
        "😕 Bu so'zlar bilan qo'shiq topilmadi.\n\n"
        "Qo'shiqning audio parchasini yuboring: ovozdan topish ancha aniqroq."
    ),
    # --- boshqa ---
    "unknown": "🤔 Buni tushunmadim. Link, ovoz, video yoki qo'shiq so'zlarini yuboring. Yordam: /help",
    "error": "⚠️ Nimadir xato ketdi. Birozdan keyin qayta urinib ko'ring. Takrorlansa, /start ni bosing.",
    "button_expired": "Bu tugma eskirgan. /start ni bosing.",
    "your_id": "🆔 Sizning Telegram ID raqamingiz: <code>{id}</code>",
    # --- buyruqlar menyusi (Telegram'dagi "/" tugmasi) ---
    "cmd_start": "Botni boshlash",
    "cmd_help": "Yordam",
    "cmd_settings": "Tilni o'zgartirish",
    "cmd_admin": "Dashboard (statistika)",
    # --- admin panel ---
    "adm_btn_open": "🛡 Admin panel",
    "adm_btn_miniapp": "📊 Dashboard",
    "adm_dash_card": "📊 <b>Dashboard</b>\n\nKunlik foydalanuvchilar, statistika, adminlar va tizim holati Mini App ichida.",
    "adm_title": "🛡 <b>Admin panel — Statistika</b>",
    "adm_users": (
        "👥 <b>Foydalanuvchilar</b>\n"
        "• Jami: <b>{total}</b> (24 soatda yangi: +{new24})\n"
        "• Faol: 24 soatda <b>{a24}</b> · 7 kunda <b>{a7}</b>\n"
        "• Tillar: 🇺🇿 {uz} · 🇷🇺 {ru} · 🇬🇧 {en} · ❔ {other}"
    ),
    "adm_apps_head": "📱 <b>Ilovalar bo'yicha yuklashlar</b> (jami: <b>{total}</b>, 24s: {d24}):",
    "adm_apps_empty": "• Hozircha yuklashlar yo'q",
    "adm_music": (
        "🎵 <b>Musiqa va qidiruv</b> (24 soatda: {m24})\n"
        "• Ovoz/videodan topish: <b>{recognize}</b>\n"
        "• Qo'shiq yuklash (1–10): <b>{audio}</b>\n"
        "• Videodan audio: <b>{extract}</b>\n"
        "• Matndan qidiruv: <b>{search}</b>\n"
        "• Qo'shiq matni: <b>{lyrics}</b>"
    ),
    "adm_count": "👮 Adminlar: <b>{count}</b> ta",
    "adm_btn_refresh": "🔄 Yangilash",
    "adm_btn_admins": "👮 Adminlar",
    "adm_btn_add": "➕ Admin qo'shish",
    "adm_btn_del": "🗑 {uid}",
    "adm_admins_title": "👮 <b>Adminlar ro'yxati</b>\n\n👑 Bosh admin: {owner}\n{items}",
    "adm_admins_none": "• Qo'shimcha adminlar yo'q",
    "adm_ask_id": (
        "👤 Yangi adminning <b>Telegram ID</b> raqamini yuboring\n"
        "(u botga <code>/id</code> yozib bilishi mumkin)\n"
        "yoki uning xabarini shu yerga <b>forward</b> qiling."
    ),
    "adm_bad_id": "⚠️ Noto'g'ri ID. Raqamli ID yuboring (yoki xabari ochiq bo'lgan foydalanuvchidan forward qiling).",
    "adm_added": "✅ Admin qo'shildi: {user}",
    "adm_exists": "ℹ️ Bu foydalanuvchi allaqachon admin: {user}",
    "adm_removed": "🗑 Adminlikdan olindi: {user}",
    "adm_granted": "🎉 Siz bot admini etib tayinlandingiz. Ochish uchun: /admin",
    "adm_only_owner": "⛔ Faqat bosh admin adminlarni o'zgartira oladi.",
}
