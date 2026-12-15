"""English texts. Same keys as uz.py."""

TEXTS: dict[str, str] = {
    # --- language ---
    "choose_lang": "🌐 Tilni tanlang\n🌐 Выберите язык\n🌐 Choose language",
    "lang_name": "English",
    "lang_changed": "✅ Language changed: English",
    # --- welcome and menu ---
    "welcome": (
        "Hi! Here's what I can do:\n\n"
        "📥 Send a link — I'll download the video or photos\n"
        "🎵 Send voice, audio, video, or lyrics — I'll find the song\n\n"
        "No buttons needed: just send it."
    ),
    # Legacy bottom-menu buttons: still work if an old keyboard remains in chat.
    "btn_download": "📥 Download",
    "old_btn_reminders": "⏰ My reminders",
    "menu_updated": (
        "✨ Bot updated: bottom buttons are no longer needed.\n\n"
        "📥 Send a link — I'll download the video or photos.\n"
        "🎵 Send voice, video, or lyrics — I'll find the song."
    ),
    "btn_music": "🎵 Find song",
    "btn_settings": "⚙️ Settings",
    "btn_help": "❓ Help",
    "btn_back": "⬅️ Back",
    "btn_cancel": "❌ Cancel",
    "btn_change_lang": "🌐 Change language",
    # --- sections ---
    "download_hint": (
        "📥 Send a video or photo link here.\n\n"
        "Supported sites: YouTube, Instagram, TikTok, Pinterest, Facebook, Snapchat."
    ),
    "coming_soon": "🚧 This feature is being prepared and will be available soon.",
    # --- download ---
    "checking": "🔎 Checking link...",
    "downloading": "⏳",
    "video_caption": "Downloaded via {bot} 🚀📥",
    "btn_find_song": "🎵 Download song",
    "btn_get_audio": "🎧 Download audio",
    "btn_add_group": "➕ Add to group",
    "in_progress": "⏳ Preparing, please wait a moment",
    "group_hello": (
        "👋 Hi! Send an Instagram, YouTube, TikTok, Pinterest, or Facebook link to the group — "
        "I'll download the video right here. Use the buttons under the video to get the song or audio."
    ),
    "group_need_admin": "⚠️ I can't see links in this group yet. Please make me a group admin.",
    "too_many_queued": "📥 You have too many active tasks. Wait for them to finish, then send more.",
    "bad_site": (
        "🚫 I don't support this website.\n"
        "Supported sites: YouTube, Instagram, TikTok, Pinterest, Facebook, Snapchat."
    ),
    "err_private": "🔒 This post is private or requires login. I can't download private posts.",
    "err_hidden": (
        "🔒 Instagram isn't showing this post without login: it may be private, login-only, or deleted. "
        "The bot only downloads public posts."
    ),
    "err_blocked": "🚫 This site blocked the download for now, please try again later.",
    "err_unreachable": (
        "🚫 This site isn't reachable from the bot's network (it may be blocked by the provider). "
        "Can't download right now."
    ),
    "err_not_found": "🤷 Video not found: it may have been deleted or the link is wrong. Check the link and try again.",
    "err_no_media": (
        "🖼 Couldn't download this post: its photos require login. "
        "I don't log in to accounts, so I can't download such posts."
    ),
    "err_live": "📡 Live streams can't be downloaded. Try again after the stream ends.",
    "err_playlist": "📃 That's a playlist link. Please send a link to a single video.",
    "err_too_big": "📦 Video is too large: the bot can send files up to {limit} MB. Try a shorter video.",
    "too_big_audio": "📦 Video is larger than {limit} MB. Sending its audio instead...",
    "err_timeout": "⌛ Download took too long. Please try again later.",
    "err_failed": "😕 Couldn't download the video from this link. Check the link and try again.",
    "settings_title": "⚙️ <b>Settings</b>\n\n🌐 Language: {lang_name}",
    "help": (
        "❓ <b>How to use</b>\n\n"
        "📥 <b>Download</b> — send a video or photo link "
        "(YouTube, Instagram, TikTok, Pinterest, Facebook, Snapchat).\n"
        "🎵 <b>Find song</b> — send a voice message, audio, or video. "
        "Or type 3–4 words from the song.\n"
        "🌐 <b>Language</b> — /settings\n\n"
        "No buttons needed: whatever you send, I'll understand."
    ),
    # --- song recognition and audio extraction ---
    "music_ask": (
        "🎵 To find a song, send:\n"
        "• a voice message, audio, or video (10–20 seconds of the song)\n"
        "• or type 3–4 words you remember from the lyrics here"
    ),
    "btn_youtube": "▶️ On YouTube",
    "btn_video": "🎬 Video",
    "btn_lyrics": "📄 Lyrics",
    "song_lyrics_not_found": "😕 Lyrics for this song were not found.",
    "err_track": "😕 Couldn't download this song. Try another number from the list.",
    "err_track_too_big": "📦 This track is too long or large. Try another number from the list.",
    "btn_google": "🔎 Search on Google",
    "listening": "🔎 Searching...",
    "extracting": "🔊 Extracting audio...",
    "searching": "🔎 Searching...",
    "song_title": "🎵 <b>{artist} — {title}</b>",
    "song_item": "{n}. {title}{duration}",
    "found_by": "Found via {bot} 🚀",
    "song_not_found": (
        "😕 Shazam couldn't recognize a song in this clip.\n\n"
        "Usually this happens when the video has talking/voice-over, or the song is sped up/slowed down.\n\n"
        "Send a clearer 10–20 second music clip, or type the song title or a line from the lyrics."
    ),
    "audio_ready": "🔊 Video audio\n\nDownloaded via {bot} 🚀📥",
    "err_file_too_big": (
        "📦 File is larger than 20 MB: Telegram doesn't let bots download larger files.\n"
        "Send a shorter clip (10–20 seconds is enough for a song)."
    ),
    "err_no_audio": "🔇 This video has no audio.",
    "err_bad_file": "😕 Couldn't read this file. Please send another file.",
    "err_media_timeout": "⌛ File processing took too long. Send a shorter clip.",
    "err_tg_network": "📶 Couldn't fetch the file from Telegram: connection is too slow. Try again in a minute.",
    "shazam_busy": (
        "⏳ Shazam is busy right now (the free service has a per-minute limit).\n\n"
        "I'll retry automatically in 1 minute: the answer will appear in this message. You can send other links meanwhile."
    ),
    "shazam_gave_up": (
        "⚠️ Shazam hasn't responded for several minutes.\n\n"
        "Try sending it again later, or type the song title (or a line from it) to search by text immediately."
    ),
    "song_by_name": "🔎 Shazam couldn't recognize it by audio. Results by file name:",
    "track_replaced": "ℹ️ Option {bad} couldn't be downloaded (YouTube error), sent option {good} instead.",
    "err_recognizer": "⚠️ Song recognition service isn't responding right now. Please try again later.",
    "search_empty": "✍️ Type a song title or artist name.",
    "search_head": "🔍 <b>{query}</b>",
    "too_many_searches": "✋ You're searching too fast. Try again in a minute.",
    "first_page": "This is the first page",
    "no_more_results": "No more results",
    "btn_prev": "⬅️",
    "btn_close": "❌",
    "btn_next": "➡️",
    "lyrics_found": "🔎 <b>Matching songs:</b>",
    "lyrics_guessed": "🤖 <b>AI Guess</b> (not exact — listen and verify):",
    "lyrics_item": "{n}. <b>{title}</b> — {artist}{duration}",
    "lyrics_page": " · 📄 <a href=\"{url}\">Lyrics</a>",
    "lyrics_not_found": (
        "😕 No song found matching those words.\n\n"
        "Send an audio clip of the song: recognition by sound is much more accurate."
    ),
    # --- other ---
    "unknown": "🤔 I didn't understand that. Send a link, voice message, video, or song lyrics. Help: /help",
    "error": "⚠️ Something went wrong. Please try again later. If it persists, press /start.",
    "button_expired": "This button has expired. Press /start.",
    "your_id": "🆔 Your Telegram ID: <code>{id}</code>",
    # --- command menu (Telegram "/" button) ---
    "cmd_start": "Start bot",
    "cmd_help": "Help",
    "cmd_settings": "Change language",
    "cmd_admin": "Dashboard (stats)",
    # --- admin panel ---
    "adm_btn_open": "🛡 Admin panel",
    "adm_btn_miniapp": "📊 Dashboard",
    "adm_dash_card": "📊 <b>Dashboard</b>\n\nDaily users, statistics, admins, and system health inside the Mini App.",
    "adm_title": "🛡 <b>Admin Panel — Statistics</b>",
    "adm_users": (
        "👥 <b>Users</b>\n"
        "• Total: <b>{total}</b> (new 24h: +{new24})\n"
        "• Active: 24h <b>{a24}</b> · 7d <b>{a7}</b>\n"
        "• Languages: 🇺🇿 {uz} · 🇷🇺 {ru} · 🇬🇧 {en} · ❔ {other}"
    ),
    "adm_apps_head": "📱 <b>Downloads by platform</b> (total: <b>{total}</b>, 24h: {d24}):",
    "adm_apps_empty": "• No downloads yet",
    "adm_music": (
        "🎵 <b>Music &amp; search</b> (24h: {m24})\n"
        "• Recognized from audio/video: <b>{recognize}</b>\n"
        "• Song downloads (1–10): <b>{audio}</b>\n"
        "• Audio extracted: <b>{extract}</b>\n"
        "• Text searches: <b>{search}</b>\n"
        "• Song lyrics: <b>{lyrics}</b>"
    ),
    "adm_count": "👮 Admins: <b>{count}</b>",
    "adm_btn_refresh": "🔄 Refresh",
    "adm_btn_admins": "👮 Admins",
    "adm_btn_add": "➕ Add admin",
    "adm_btn_del": "🗑 {uid}",
    "adm_admins_title": "👮 <b>Admin list</b>\n\n👑 Owner: {owner}\n{items}",
    "adm_admins_none": "• No extra admins",
    "adm_ask_id": (
        "👤 Send the new admin's <b>Telegram ID</b>\n"
        "(they can get it with <code>/id</code>)\n"
        "or <b>forward</b> their message here."
    ),
    "adm_bad_id": "⚠️ Invalid ID. Send a numeric user ID or forward a message from an open profile.",
    "adm_added": "✅ Admin added: {user}",
    "adm_exists": "ℹ️ Already an admin: {user}",
    "adm_removed": "🗑 Removed from admins: {user}",
    "adm_granted": "🎉 You have been appointed as a bot admin. Open: /admin",
    "adm_only_owner": "⛔ Only the owner can manage admins.",
}
