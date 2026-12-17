# Hammasi bittada — Telegram bot

Bitta botda: video va rasm yuklash, qo'shiq topish.
Hammasi tekin vositalar bilan ishlaydi.

## Hozir nima ishlaydi

- **Pastki menyu yo'q, tugma bosish shart emas.** Bot nima yuborilganini o'zi tushunadi:
  link — yuklaydi; ovoz, audio yoki video — qo'shiqni topadi; matn — qo'shiqni so'zlaridan qidiradi.
  Eski menyusi bor foydalanuvchida bot uni birinchi xabarda o'zi bir marta olib tashlaydi.
- `/start`: birinchi marta til tanlash (🇺🇿 O'zbekcha / 🇷🇺 Русский), keyin salom.
- `/settings`: tilni o'zgartirish. `/help`: yordam. `/id`: Telegram ID raqamingiz (`ADMIN_ID` uchun kerak).
- Har bir yuklash va qidiruv vaqti `logs/bot.log` ga yoziladi (masalan, `instagram: tayyorlash 2.2 s,
  Telegram'ga yuborish 3.2 s`, `Shazam: topildi, 1.8 s`). Link va matnning o'zi yozilmaydi.
- **Yuklash (YouTube, Instagram, TikTok, Pinterest, Facebook, Snapchat):** link tashlansa, bot
  video yoki rasmlarni yuklab yuboradi.
  - Savol berilmaydi: 1080p gacha, 50 MB ga sig'adigan eng yaxshi sifat darhol yuklanadi.
    YouTube'da bot avval videoni bir marta o'qib, sig'adigan eng yuqori sifatni o'zi tanlaydi.
  - Bir nechta rasm/videoli post 10 tadan albom bo'lib keladi (bitta postdan 20 tagacha fayl).
    GIF alohida yuboriladi.
  - Fayl 50 MB dan katta chiqsa, bot pastroq sifatni o'zi sinaydi.
  - Format: MP4, H.264 + AAC (iPhone'da ham ochiladi). Vaqtinchalik fayllar har doim o'chiriladi.
  - **Kesh:** bir marta yuborilgan post qayta so'ralsa (1 oydan keyin ham), qayta yuklanmaydi, darhol
    yuboriladi (Telegram'dagi nusxasi ishlatiladi).
  - **Bir xil link bir vaqtda bir marta yuklanadi:** 100 kishi bir xil linkni bir vaqtda yuborsa, video bir
    marta yuklanadi, qolganlar `⏳` bilan kutib, tayyor nusxani darhol oladi.
  - **Navbat yo'q — ishlar bir-birini kutmaydi (egasining talabi, 2026-12-10 kechqurun):** ish ketayotganda
    yuborilgan 2-, 3-link, fayl yoki bosilgan tugma **darhol, alohida** boshlanadi. Bittasi sekin yoki
    osilib qolsa ham (masalan, 106 s lik video), qolganlari uni kutmaydi. "Navbatingiz: 2-o'rin" kabi
    sanoqlar yo'q. Chegara: bir odamning bir vaqtdagi ishlari 20 tagacha (21-si: "📥 Ishlaringiz ko'p...").
  - Kompyuterni zo'riqtirmaslik uchun bir vaqtda `MAX_PARALLEL` ta (standart 4 ta, `.env` da) **yuklash** bo'ladi.
    Yuklash joyi faqat yuklash paytida band: Telegram'ga sekin yuborilayotgan video boshqalarning yuklashini
    to'xtatmaydi. Ikkalasi ham osilib qolsa, uchinchisi ⏳ bilan kutadi (har bir yuklashning vaqt chegarasi bor).
  - **Sayt vaqtincha javob bermasa** (vaqt tugadi, "ruxsat bermadi", noma'lum xato), bot 10 va 30 soniyadan
    keyin **jimgina** yana urinadi (jami 3 marta): `⏳` o'z joyida turadi, "(2/3)" kabi sanoq chiqmaydi
    (urinishlar logga yoziladi). O'chirilgan, yopiq, jonli efir kabi holatlarda qayta urinilmaydi: sababi
    darhol aytiladi.
  - Faqat ruxsat etilgan saytlar. Yopiq (private) akkauntlar postlari yuklanmaydi.
    Instagram ba'zi postlarni akkauntsiz umuman ko'rsatmaydi (brauzerda ham "Post isn't available").
    **Bot uchun alohida Instagram akkaunti** ulangan bo'lsa (4-bo'lim, `INSTAGRAM_COOKIES`), bot bunday
    postni shu akkaunt bilan yana bir marta oladi. Ulanmagan bo'lsa yoki akkaunt bilan ham bo'lmasa:
    "🔒 Instagram bu postni akkauntsiz ko'rsatmayapti". **Egasining qarori (2026-12-10):** dastlabki
    "login talab qiladigan kontent yuklanmasin" qoidasi shu darajada o'zgardi. Xavf: Instagram bot
    akkauntini bloklashi mumkin; shaxsiy akkauntingizni ishlatmang.
  - Har bir yuklangan fayl ostida: `@MFounders_bot orqali yuklab olindi 🚀📥` (bot nomi Telegram'dan
    o'zi olinadi). Topilgan qo'shiq ostida: `@MFounders_bot orqali topildi 🚀`.
  - **Instagram va Pinterest** navbatsiz va holat xabarisiz yuboriladi: chat tepasida faqat
    "video yuborilmoqda..." yozuvi chiqadi, keyin darhol video.
  - Instagram tezligi uchun: bot yoqilganda Instagram bilan aloqa oldindan ochiladi; yt-dlp'ning
    ortiqcha "post ochiqmi?" so'rovi o'tkazib yuboriladi (yopiq postlar baribir kelmaydi);
    Telegram'ga faylning umumiy manzili (`scontent.cdninstagram.com`) beriladi, shunda Telegram
    faylni o'ziga yaqin serverdan oladi.
- **Video ostidagi tugmalar (2026-12-10):**
  - `🎵 Qo'shiqni yuklab olish` — videodagi qo'shiqning 10 variantli kartochkasi (`🎬 Video` | `📄 Matni`, `1`–`10`)
    videoga javob bo'lib keladi; qo'shiqning o'zi (M4A) faqat raqam (`1`–`10`) bosilganda yuboriladi.
  - `🎧 Audioni yuklab olish` — videoning o'z ovozi (M4A). Saqlangan ovozdan bir zumda olinadi: Telegram'dan
    yuklanmaydi, 20 MB dan katta videoda ham ishlaydi.
  - `➕ Guruhga qo'shish` — botni guruhga qo'shish (pastda: "Guruhda").
- **Hech narsa o'zi yuborilmaydi — faqat tayyorlab turadi (egasining talabi, 2026-12-10):** video
  yuborilgach bot fonda qo'shig'ini topadi va tayyorlab qo'yadi, lekin **tugma bosilmaguncha hech narsa
  chiqarmaydi** (avval kartochka o'zi kelardi — olib tashlandi). Bosilganda hammasi tayyor turadi:
  Shazam, YouTube qidiruvi va yuklash kutilmaydi.
  - Qo'shiq qayerdan topiladi: avval saytning o'zi aytganidan (TikTok, YouTube, Instagram reel'dagi
    "♫ Ijrochi · Nomi"), bo'lmasa Shazam videoning ovozini tinglaydi (so'nggi 10 daqiqada 429 bo'lmagan bo'lsa).
    Instagram'ning "Original audio" si qo'shiq nomi emas: unda Shazam ishlaydi.
    **Haqiqiy sinov (2026-12-10, telefon hotspot'i):** "Mene Gel" reel'i (`Dgpzq17zqTW`) akkauntsiz
    javobda "original ovoz" bo'lib keldi; Shazam uni ovozidan topdi.
  - **Tartib (egasining talabi):** topilishi bilan avval **dastlabki 3 ta qo'shiq**, keyin **`🎬 Video`**
    (1080p gacha — 50 MB ga sig'adigan eng yuqori sifat) oldindan yuklanadi. Video uchun ombor kanali kerak
    (4-bo'lim): kanalsiz oldindan yuklangan video baribir Telegram'ga sekin yuborilardi, shuning uchun
    kanalsiz video oldindan yuklanmaydi (internet tejaladi).
  - Video 240 soniyada tayyor bo'lmasa yoki yangi qo'shiq kelsa — eski video tashlanadi va bot keyingisiga
    o'tadi: bitta video bilan ovora bo'lib qolmaydi. Fondagi ishlar odamlarning ishlarini kutdirmaydi.
  - Topilmasa yoki Shazam band bo'lsa — tugma baribir ishlaydi (bosilganda o'sha paytda qidiriladi).
  - `🎬 Video` dan kelgan videoda fonda hech narsa qilinmaydi: qo'shig'i allaqachon ma'lum.
- **Takror bosish — ikki marta yuborilmaydi (egasining talabi):** avval "1" ni 7 marta bosish
  7 ta bir xil qo'shiq yuborgan edi. Endi:
  - ish hali ketayotgan bo'lsa — yangi ish qo'shilmaydi, faqat qalqib chiquvchi yozuv: "⏳ Tayyorlanyapti";
  - natija kelgandan keyin 30 soniya ichida yana bosilsa ("ikki marta tegish") — takror yuborilmaydi;
  - 30 soniyadan keyin so'ralsa — Telegram'dagi nusxadan darhol yana yuboriladi ("☝️ Mana u" xabarisiz).
- **Qo'shiq topish (ovozdan, Shazam):** audio, ovozli xabar, video yoki dumaloq video yuborilsa,
  bot darhol qidiradi.
  - **Ovoz Telegram'dan qayta yuklanmaydi (2026-12-10):** avval Shazam uchun bot o'zi yuborgan videoni
    Telegram'dan qayta yuklab olardi. Sekin internetda bu bitta urinishda 120 s gacha kutardi: logda fondagi
    tinglash 334 s, tugma javobi 244 s, orqasidagi ishlar 100–300 s kutgan (Shazam'ning o'zi 4 s). Endi:
    - YouTube, TikTok, Facebook: video yuborilgach, fayl o'chishidan oldin uning ovozi saqlanadi
      (ffmpeg, qayta kodlanmaydi, <1 s);
    - Instagram, Pinterest (faylni Telegram o'zi oladi): postdagi alohida ovoz fayli saytdan olinadi;
    - Telegram'dan — faqat ikkalasi bo'lmasa (masalan, keshdan yuborilgan, ovozi saqlanmagan video).
    Ovoz nusxalari `data/sounds/` da 24 soat turadi (ko'pi bilan 300 ta), bot qayta yoqilganda o'chmaydi.
    `🎵 Qo'shiqni yuklab olish` va `🎧 Audioni yuklab olish` ham shu nusxani ishlatadi: Telegram'ning 20 MB
    chegarasi ularga ta'sir qilmaydi.
    **Haqiqiy sinov** ("Mene Gel" reel'i, hotspot): post ma'lumoti 7.7 s, ovoz **79 KB 0.8 s** da, Shazam
    **3.8 s** da "Uzeyir Mehdizade — Mene Gel" ni topdi.
  - **Bir fayl bir marta eshitiladi:** topilgan qo'shiq fayl bo'yicha (`file_unique_id`) bazada saqlanadi.
    Shu video yoki ovoz 2 kun, 1 oy keyin yana yuborilsa yoki forward qilinsa, Shazam'siz darhol javob
    beriladi. Variantlar ro'yxati 30 kundan keyin YouTube'dan yangilanadi; "topilmadi" 1 kundan keyin
    qayta sinaladi.
  - Fayldan 15 soniyalik parcha olinadi. Topilmasa, boshqa joyidan yana bir marta urinadi.
  - **Tezlashtirilgan / sekinlashtirilgan qo'shiq** (Reels va TikTok'da ko'p): ikkala parcha mos kelmasa va
    oxirgi daqiqada Shazam'ga boshqa so'rov bo'lmagan bo'lsa, o'rtadan tezligi asliga qaytarilgan parcha
    (×0.8 va ×1.25) sinaladi. 2026-12-10 da haqiqiy sinov: ×1.25 tezlashtirilgan "Never Gonna Give You Up"ni
    Shazam oddiy parchalardan tanimadi, ×0.8 qaytarilgan parchadan topdi (4.0 s, 3 so'rov).
  - **Shazam topmasa — nomi bo'yicha:** audio faylning ijrochisi/nomi yoki fayl nomi, link orqali yuklangan
    videoning sarlavhasi (YouTube'da ko'pincha qo'shiq nomi) bo'yicha YouTube'dan 10 ta natija chiqadi:
    "🔎 Shazam ovozdan aniq topolmadi. Fayl nomiga qarab topilganlari:". "Video by ...", `VID_2024...`,
    heshteglar kabi hech narsa demaydigan nomlar ishlatilmaydi. Shundan keyingina "topilmadi".
  - **Shazam band (429) bo'lsa — xato emas:** "⏳ Shazam hozir band... 1 daqiqadan keyin o'zim qayta
    urinaman". Odamning navbati bo'shaydi (keyingi linklari kutmaydi). Bot fonda 1, 2 va 4 daqiqadan keyin
    yana so'raydi, javob (kartochka) **o'sha xabarga** keladi. ~7 daqiqada ham bo'lmasa — nomi bo'yicha
    natijalar yoki "Shazam bir necha daqiqadan beri javob bermayapti". Bot shu daqiqalarda qayta yoqilsa,
    kutayotgan urinishlar yo'qoladi (logda nechtasi yozib qo'yiladi).
  - Telegram'dan faylni olish internet sekin bo'lganda uzilishi mumkin (2026-12-10 14:38 da shunday bo'lib,
    odamga "xato" chiqqan edi): endi 5 va 15 soniyadan keyin yana urinadi (jami 3 marta). Bu faqat siz
    o'zingiz yuborgan ovoz, golos va videolarga tegishli: botning o'z videolari ovozi kompyuterda saqlanadi.
  - Qidirish paytida `🔎 Qidiryapman...` turadi. Qo'shiq topilishi bilan shu xabarning o'zida nomi chiqadi,
    ~1 soniyadan keyin YouTube'dagi 10 ta varianti (asl, sekinlashtirilgan, uzaytirilgan va h.k.)
    davomiyligi bilan, birinchi qatorda yonma-yon `🎬 Video` va `📄 Matni`, ostida `1` … `10` tugmalari (5 tadan). Yangi xabar yuborilmaydi.
  - `1` … `10` — qo'shiqning o'zi keladi: M4A audio (YouTube videosining ovozi), nomi, ijrochisi va
    muqovasi bilan. Yuklash odatda 5–10 soniya; ish davomida ro'yxatga javob tarzida `⏳` turadi.
    Ro'yxat chiqishi bilan **dastlabki 3 ta qo'shiq fonda oldindan yuklab qo'yiladi** (`.env` dagi
    `PREFETCH_COUNT`, standart 3): `1` darhol, `2`–`3` 2 soniya keyin parallel boshlanadi (sekin internetda
    uchtasi bir vaqtda boshlansa, 1-qo'shiq ham sekinlashib ketardi — o'lchangan): `1`–`3` bosilganda yuklash kutilmaydi.
    **Ombor kanali** sozlangan bo'lsa (pastda, 4-bo'lim), tayyor qo'shiqlar kanalga saqlanadi va `1`–`3`
    istalgan odamga ~0.3–1 s da keladi. Bir xil qo'shiqni bir vaqtda ko'p odam so'rasa, u bir marta yuklanadi.
    Bir marta yuborilgan qo'shiq keshga tushadi: keyingi safar darhol keladi. 50 daqiqadan uzun
    variantlar va jonli efirlar olinmaydi. `🎬 Video` — birinchi variantning videosi; `📄 Matni` — qo'shiqning so'zlari (LRCLIB / Genius).
    **Bosilgan variant yuklanmasa** (YouTube bermadi, yosh cheklovi, juda katta...), shu ro'yxatdagi keyingi
    variant (ko'pi bilan yana 3 tasi) yuboriladi va izoh qoladi: "ℹ️ 3-variant yuklanmadi (YouTube bermadi),
    o'rniga 4-variant yuborildi". Hammasi bo'lmasagina xato aytiladi.
  - **Diqqat (egasining qarori, 2026-12-10):** dastlabki "to'liq MP3 tarqatma" qoidasi bekor qilindi.
    Mualliflik huquqi bo'yicha shikoyat kelsa, Telegram botni cheklashi mumkin.
  - Telegram botga 20 MB gacha faylni beradi. Kattasi bo'lsa, bot qisqaroq parcha so'raydi.
- **Qo'shiq topish (matndan), @Instagrambot kabi:** istalgan matn yozing, **bitta so'z ham bo'ladi**
  (`Parvona`). Javob ~1 soniyada, xabarning o'zida:
  - `🔍 Parvona`, keyin YouTube'dagi 10 ta natija: nomi va davomiyligi. Faqat qo'shiq uzunligidagi
    videolar (30 s dan 15 daqiqagacha): soatlik spektakl, efir va kanallar chiqmaydi. Birorta ham qo'shiq
    uzunligida bo'lmasa, "topilmadi" o'rniga 50 daqiqagacha bo'lgan hamma videolar ko'rsatiladi.
  - Tugmalar: `1` … `10` (5 tadan qatorda), oxirida `⬅️ ❌ ➡️`. `➡️` keyingi 10 tani shu xabarning o'zida
    ko'rsatadi (ko'pi bilan 60 ta natija), `❌` ro'yxatni o'chiradi. Qidiruv natijasi 24 soat eslab
    qolinadi (bazada, bot qayta yoqilsa ham): sahifa almashtirish va bir xil so'rov darhol javob beradi.
  - Qidiruv "band" hisoblanmaydi: video yuklanayotganda ham qidirish mumkin. Chegara: daqiqasiga 20 ta.
  - Qidiruv 0.7 s dan uzoq cho'zilsa, avval `🔎 Qidiryapman...` chiqadi, natija shu xabarda keladi.
  - **Zaxira:** YouTube hech narsa topmasa, Genius (qo'shiq so'zlari) va iTunes bir vaqtda so'raladi,
    keyin Gemini taxmini (kalit bo'lsa, "🤖 Taxmin" deb belgilanadi). Javobda `📄 Matni` havolasi bor,
    qo'shiqning matni botda chiqmaydi. Hech narsa topilmasa: `🔎 Google'da qidirish` tugmasi.
- **Ovozni ajratish** endi alohida taklif qilinmaydi (video yuborilsa, darhol qo'shiq qidiriladi).
  Eski xabarlardagi `🔊 Ovozini ajratish` tugmasi ishlashda davom etadi.

---

## 1. Kerakli dasturlar

Bu kompyuterda hammasi o'rnatilgan. Yangi kompyuterda PowerShell'da bittadan ishlating:

```powershell
winget install -e --id Python.Python.3.12
```

```powershell
winget install -e --id Gyan.FFmpeg
```

```powershell
winget install -e --id DenoLand.Deno
```

Keyin loyiha papkasida Python muhitini yarating va kutubxonalarni o'rnating:

```powershell
py -3.12 -m venv .venv
```

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
```

## 2. Bot tokenini olish (@BotFather)

1. Telegram'da **@BotFather** ni oching (nomi yonida ko'k belgi bor, bu rasmiy bot).
2. `/newbot` deb yuboring.
3. Bot nomini yozing, masalan: `Hammasi bittada`.
4. Username yozing. U lotin harflarida bo'lib, `bot` bilan tugashi kerak, masalan: `hammasi_bittada_uz_bot`.
   Band bo'lsa, boshqasini o'ylang.
5. BotFather uzun token beradi, ko'rinishi shunday: `123456789:AAH...`.
   **Uni hech kimga ko'rsatmang va chatga tashlamang.** Tokenni bilgan odam botingizni boshqara oladi.
   Agar token tarqalib ketsa: BotFather'da `/revoke` buyrug'i bilan yangisini oling.

## 3. Gemini API kaliti (Google AI Studio)

Bu kalit qo'shiq so'zlaridan qidirishda zaxira usul uchun kerak. Kalitsiz ham bot ishlaydi,
faqat Gemini taxmini o'chiq bo'ladi.

1. <https://aistudio.google.com/apikey> sahifasini oching va Google hisobingiz bilan kiring.
2. Shartlarni o'qib, rozilik bering. Yangi hisob uchun Google loyihani va kalitni o'zi yaratadi.
   Agar kalit ko'rinmasa, **Create API key** tugmasini bosing.
3. Kalitni nusxalang.

Bilib qo'ying:
- O'zbekiston ruxsat berilgan davlatlar ro'yxatida bor.
- Yangi hisob **bepul tarifda (Free Tier)** boshlanadi, karta kerak emas.
  **Billing (to'lov) ulamang.** Ulasangiz, xizmat pullik bo'lib qolishi mumkin.
- Bepul tarifda Google yuborilgan matn va ovozdan o'z mahsulotlarini yaxshilashda foydalanadi.

## 4. `.env` faylini to'ldirish

`.env` — maxfiy sozlamalar fayli. U faqat sizning kompyuteringizda turadi va GitHub'ga chiqmaydi
(`.gitignore` ichida).

Namunadan nusxa oling:

```powershell
Copy-Item .env.example .env
```

Bloknotda oching:

```powershell
notepad .env
```

`BOT_TOKEN=` dan keyin BotFather bergan tokenni qo'ying (bo'sh joy va qo'shtirnoqsiz), keyin saqlang.
`GEMINI_API_KEY=` dan keyin AI Studio kalitini qo'ying (xohlasangiz, keyinroq ham bo'ladi).
`GEMINI_MODEL=gemini-3.5-flash-lite` qatori ham bo'lsin: bu bepul tarifda ishlaydigan yengil model.
Eski `.env` faylingizda bu qator bo'sh bo'lsa, o'zingiz yozib qo'ying.
`ADMIN_ID` ni bot ishga tushgach, unga `/id` yozib bilib olasiz.
`PREFETCH_COUNT=3` bo'lsin (eski `.env` da `1` turgan bo'lsa, `3` qiling yoki qatorni o'chiring).

**Ombor kanali (tekin, qattiq tavsiya etiladi).** Pro botlar shunday qiladi: tayyor qo'shiq va `🎬 Video`
Telegram'ga oldindan bir marta yuklanadi, keyin istalgan odamga **bir zumda** yuboriladi. Kanalsiz tayyor
qo'shiq ham har safar kompyuterdan Telegram'ga yuboriladi: 2026-12-10 da hotspot'da bu 19 s oldi,
`🎬 Video` 54 s. 2026-12-10 kechqurun tekshirildi: kanal hali ulanmagan.

1. Telegram'da yangi **yopiq (private)** kanal oching, masalan "MusicFinder ombor".
2. Botni kanalga **admin** qiling ("xabar yuborish" huquqi bilan).
3. Bot oynasida (log) shunday qator chiqadi: `STORAGE_CHAT_ID=-100...`. Shu qatorni `.env` ga yozing va
   botni qayta yoqing. Logda "Ombor kanali tayyor" chiqsa — ishlayapti.

Kanalga daqiqasiga ko'pi bilan 18 ta qo'shiq saqlanadi (Telegram chegarasi ~20). Kanal xabarlarini
o'chirmang: ombor shu. Kanal sozlanmasa yoki ishlamasa, bot kanalsiz ishlayveradi.

**Instagram akkaunti (ixtiyoriy, tekin).** Instagram ba'zi ochiq postlarni akkauntsiz bermaydi. Bot uchun
alohida akkaunt ulansa, bot bunday postni shu akkaunt bilan oladi (avval baribir akkauntsiz urinadi, chunki
u tezroq). Yopiq (private) akkauntlarning postlari baribir ochilmaydi.

1. Bot uchun **yangi** Instagram akkaunt oching. **Shaxsiy akkauntingizni ishlatmang:** Instagram bot
   akkauntini bloklashi mumkin.
2. Kompyuterdagi brauzerda shu akkaunt bilan `instagram.com` ga kiring.
3. Brauzerga "Get cookies.txt LOCALLY" kengaytmasini o'rnating (tekin). `instagram.com` sahifasida uni
   bosib, **faqat shu sayt** cookie'larini `D:\✈️\data\instagram_cookies.txt` ga saqlang.
4. Bu fayl — akkauntingiz kaliti. Uni hech kimga va hech qaysi chatga yubormang. `data/` papkasi GitHub'ga
   chiqmaydi (`.gitignore` ichida). Bot faylning ichini logga yozmaydi.
5. `.env` ga yozing: `INSTAGRAM_COOKIES=data/instagram_cookies.txt`, keyin botni qayta yoqing. Logda
   "Instagram akkaunti ulangan" chiqsa — tayyor. "fayl topilmadi" chiqsa — 3-qadamdagi manzilni tekshiring.

Akkauntdan chiqib ketsangiz (yoki Instagram cookie'ni eskirtirsa), logda "Instagram akkaunt bilan ham
bermadi" chiqadi: 2–3-qadamni qaytaring.

## 5. Botni ishga tushirish

```powershell
.\.venv\Scripts\python.exe -m bot.main
```

`Start polling` yozuvi chiqsa, bot ishlayapti. Telegram'da botingizga `/start` yozing.
**To'xtatish: oynada Ctrl+C ni 3 soniya ichida 2 marta bosing.** Bitta Ctrl+C botni to'xtatmaydi, faqat logga
"To'xtatish uchun 3 soniya ichida yana Ctrl+C bosing" yozadi. Sababi: 2026-12-10 da bot "o'zi to'xtab
qoldi" — logda aynan Ctrl+C dan to'xtash izi bor edi (masalan, logni nusxalash uchun bot oynasida Ctrl+C
bosilganda). Bot faqat shu oyna ochiq turganda ishlaydi: oynani yopsangiz, bot hech narsa yozmasdan o'chadi.
Logni **bot oynasidan nusxalamang** — ikkinchi PowerShell oynasini oching va logni o'sha yerda ko'ring.
Bot yozgan xabarlar `logs\bot.log` fayliga ham saqlanadi (token u yerga tushmaydi).
Xato bo'lsa, shu faylni ko'rib chiqish mumkin:

```powershell
Get-Content .\logs\bot.log -Tail 50
```

24/7 ishlashi uchun botni serverga qo'ying: 8-qadam.

## 6. Testlar

```powershell
.\.venv\Scripts\python.exe -m pytest
```

Testlar internetga chiqmaydi va haqiqiy tokeningizni ishlatmaydi: bot soxta Telegram bilan "gaplashadi".

## 7. yt-dlp'ni yangilash

Saytlar tez-tez o'zgaradi. Biror sayt yuklamay qo'ysa, birinchi navbatda yt-dlp'ni yangilang
(serverda bu haftada bir marta avtomatik bajariladi):

```powershell
.\.venv\Scripts\python.exe -m pip install -U "yt-dlp[default,curl-cffi]"
```

Yangi versiya raqamini `requirements.txt` dagi `yt-dlp[...]==` qatoriga ham yozib qo'ying.

## 8. Serverga qo'yish (24/7)

Bot kompyuteringiz o'chiq bo'lsa ham ishlashi uchun uni bepul Oracle Cloud serveriga qo'yamiz.
Qadam-baqadam yo'riqnoma alohida faylda: [SERVER.md](SERVER.md).

Serverda bot Docker ichida ishlaydi va qo'shimcha ravishda:
- server qayta yonsa yoki bot yiqilsa, o'zi qayta ishga tushadi;
- har kuni bazaning zaxira nusxasini oladi (`data/backups/`, oxirgi 14 tasi saqlanadi);
- har hafta yt-dlp va gallery-dl'ni yangilaydi.

---

## Loyiha tuzilishi

```
bot/
  main.py           ishga tushirish
  backup.py         bazaning zaxira nusxasi (python -m bot.backup)
  config.py         .env ni o'qish va tekshirish
  db.py             SQLite baza (data/bot.db)
  logs.py           loglar (token logga tushmaydi)
  keyboards.py      barcha tugmalar
  texts/            barcha matnlar: uz.py, ru.py
  handlers/         start, settings, download, music, cards (qo'shiq kartochkasi), storage (ombor kanali ID si),
                    groups (guruhga qo'shilganda salom), fallback
  middlewares/      foydalanuvchi va til (user.py), xatolarni ushlash (errors.py),
                    Telegram "sekinroq" desa kutib qayta yuborish (retry.py)
  services/
    links.py        linkni topish va sayt ro'yxatidan tekshirish
    downloader.py   yuklash: video — yt-dlp, rasm — gallery-dl (alohida jarayonda, vaqt chegarasi bilan)
    sender.py       Telegram'ga yuborish: bitta fayl yoki 10 tadan albom
    queue.py        navbat (bir vaqtda MAX_PARALLEL ta ish)
    limits.py       antispam, bir odamning bir vaqtdagi ishlari, takror bosish
    media.py        FFmpeg: qo'shiq uchun parcha kesish, videodan ovoz ajratish
    recognizer.py   ovozdan qo'shiq topish (Shazam)
    prepare.py      oldindan tayyorlash: videodagi qo'shiq (hech narsa yubormaydi), 3 qo'shiq + 🎬 Video, kanal
    sounds.py       videolar ovozining nusxasi (data/sounds, 24 soat): Shazam uchun Telegram'dan yuklanmaydi
    singleflight.py bir xil ish bir vaqtda bir marta
    lyrics.py       so'zlardan qo'shiq topish (Genius, zaxira: Gemini)
    process.py      tashqi dasturlarni vaqt chegarasi bilan ishga tushirish
scripts/            serverda: update.sh (yangilash), backup.sh (zaxira), install-cron.sh (avtomatik ishlar)
tests/              testlar
tmp/                vaqtinchalik fayllar (bot ishga tushganda tozalanadi)
Dockerfile          server uchun obraz: Python, FFmpeg, Deno
docker-compose.yml  serverda ishga tushirish sozlamalari
SERVER.md           serverga qo'yish yo'riqnomasi
```

### Yuklash haqida bilib qo'ying

- **TikTok** sizning internet tarmog'ingizda yopiq (kompyuterdan `tiktok.com` ga ulanib bo'lmadi).
  Shuning uchun bu kompyuterda bot TikTok uchun "Bu sayt hozir yuklashga ruxsat bermadi" deydi.
  Chet eldagi serverda (8-qadam) ishlashi kerak, lekin hali sinalmagan.
- **Instagram** OpenDNS filtri bor joyda ochilmaydi: filtr `instagram.com` o'rniga o'z to'siq sahifasini
  beradi (146.112.61.104), uning SSL sertifikati mos kelmaydi. Bunday filtrni **"sip" Wi-Fi tarmog'ining
  routeri** beradi (DNS `208.67.222.222` / `208.67.220.220` routerdan keladi, kompyuterda qo'lda yozilmagan).
  2026-12-10 dagi Windows Wi-Fi jurnali va bot logi:

  | Vaqt | Kompyuter ulangan Wi-Fi | Instagram |
  |---|---|---|
  | 14:02–14:45 | Redmi Note 14 Pro + 5G (telefon hotspot'i) | ishladi |
  | 14:45–16:01 | sip | ochilmadi |
  | 18:13 dan | sip | ochilmadi |

  Ya'ni bot kompyuterda ishlasa, Instagram uchun kompyuter **telefon hotspot'iga** ulangan bo'lishi kerak.
  Bot to'siqni aylanib o'tmaydi (boshqa DNS, proksi yo'q); "sip" filtrini o'sha tarmoq egasi boshqaradi.
  Serverda (8-qadam) bunday to'siq yo'q.
  Bot SSL sertifikat xatosini "sayt botning internetida ochilmayapti" deb tushunadi: qayta urinmaydi,
  ~2 s da "🚫 Bu sayt botning internetida ochilmayapti" deydi (avval 3 marta urinib ~45 s kutdirar va
  "ruxsat bermadi" derdi). Haqiqiy sinov: 1.9 s va 3.7 s.
- **Instagram** va **TikTok** uchun yt-dlp'ning `curl-cffi` qo'shimchasi ishlatiladi: u so'rovni oddiy
  brauzer so'roviga o'xshatadi. Proksi ishlatilmaydi. Login faqat Instagram uchun: bot akkaunti ulangan bo'lsa va post akkauntsiz ochilmasa.
- Instagram anonim so'rovlarni tez-tez cheklaydi. Ba'zan "ruxsat bermadi" javobi kelishi normal holat.
- **Instagram** (reel, video, rasmli post, karusel) tez yuboriladi: bot faylning manzilini Telegram'ga
  beradi va Telegram faylni Instagram'dan o'zi yuklab oladi. Fayl kompyuteringiz internetidan o'tmaydi.
  Telegram manzilni ocholmasa, bot fayllarni o'zi yuklab yuboradi (sekinroq). Avval doim akkauntsiz urinadi.
- **Pinterest videolari** ham shu usulda yuboriladi (20 MB gacha). Kattaroq video va rasmli pinlar
  oddiy usulda: bot yuklab oladi, keyin yuboradi. **Facebook** oddiy usulda: uning HD fayli ko'pincha
  20 MB dan katta yoki iPhone'da yomon ochiladigan VP9 formatida.
- **`pin.it` qisqa linklari:** yt-dlp ularni tanimaydi, shuning uchun bot linkni o'zi ochadi
  (`pin.it` -> `api.pinterest.com` -> pin sahifasi). Har bir qadamda manzil tekshiriladi: faqat
  `pin.it` va `*.pinterest.com`, faqat https. Rasmli pinda video yo'qligi bilinsa, yt-dlp qayta
  ishga tushmaydi.
- **Pinterest rasmli pinlari:** rasmlarning manzillari olinadi (gallery-dl, yuklamasdan, ~0.5–1.5 s) va
  Telegram'ga beriladi: Telegram rasmlarni o'zi oladi. Video bor-yo'qligi bir vaqtda tekshiriladi.
  10 ta rasmli pin avval ~21 s edi.
- **Pinterest:** faqat `pinterest.com` va `pin.it` linklari qabul qilinadi. `ru.pinterest.com`,
  `pinterest.ca` kabi davlat manzillari ruxsat ro'yxatida yo'q.
- **TikTok** bu kompyuterning internetida **yopiq** (2026-12-10 da tekshirildi): DNS va ulanish ishlaydi,
  lekin shifrlangan (TLS) ulanish javobsiz qoladi — provayder to'sig'i. Qoidaga ko'ra aylanib o'tilmaydi
  (proksi/VPN yo'q). Bot buni ~6 soniyada aniqlaydi va "🚫 Bu sayt botning internetida ochilmayapti"
  deydi (avval 45 s kutardi); natija 5 daqiqa eslab qolinadi. Har qanday yopiq saytga shunday javob beriladi.
  Serverda (chet eldagi) TikTok ochiq bo'ladi: videolar yt-dlp bilan, rasmli postlar (`/photo/`) yt-dlp
  tanimagani uchun gallery-dl bilan yuklanadi (kutubxonalar kodidan tekshirilgan, haqiqiy sinov serverda).
  Video ostidagi `🎵 Qo'shiqni yuklab olish` TikTok videosidagi qo'shiqni ham topadi.
- **Snapchat:** ochiq Spotlight, Highlight, Story va qisqa `/t/` (`snapchat.com/t/...`, `t.snapchat.com/...`)
  havolalarini bot o'zi ochadi (`bot/services/snapchat.py`, `curl_cffi` bilan Next.js App Router sahifasidan
  `.sc-cdn.net` media manzillarini oladi, chunki `yt-dlp` va `gallery-dl` eski `__NEXT_DATA__` ga tayangan).
  Snapchat'ning o'zi "This Snap isn't available on web" (404 / `videoNotFound`) degan yopiq yoki faqat ilovada
  ko'rinadigan snaplar yuklanmaydi (`err_not_found`).
- **Facebook:** ochiq videolar ishlaydi. Ba'zi videolarni Facebook faqat akkaunt bilan ko'rsatadi.
  Ular yuklanmaydi.
- Kesh `data/bot.db` bazasida turadi. Fayllarning o'zi kompyuterda saqlanmaydi, faqat Telegram'dagi
  nusxasining raqami (file_id) yoziladi.

### Tezlik (2026-12-10 da o'lchangan, uy internetida)

| Jarayon | Avval (bot logi) | Hozir (o'lchov) |
|---|---|---|
| Matndan qidirish | 2.0 s, bitta so'z rad etilardi | 0.9–1.1 s, bitta so'z ham |
| ⬅️ ➡️ sahifa | yo'q | 0 s (eslab qolingan) yoki 1.6 s (yangi 10 ta) |
| `1` → oldindan yuklangan qo'shiq | 11–67 s | darhol tayyor + Telegram'ga yuborish |
| Boshqa raqam → qo'shiq | yuklash 6.5–22.7 s | yuklash ~5–8 s + Telegram'ga yuborish |
| Instagram | 1.3–3.5 s | 1.9–2.0 s (5 daqiqa bo'sh turgandan keyin ham) |
| Pinterest, 10 ta rasm | ~21 s | ~5.5 s |
| 22 daqiqalik YouTube video | 95 s → "juda uzoq" xatosi | ~36 s da ovozi (21 MB) + yuborish |
| Video yuborilgach `🎵 Qo'shiqni yuklab olish` (fonda tayyor bo'lsa) | Shazam 3.6–11.8 s + variantlar 0.9–8 s | bazadan 0 ms + Telegram javobi |
| "Original ovoz" Instagram reel → qo'shiq kartochkasi | fonda 334 s, tugma 244 s (video Telegram'dan qayta) | ovoz 79 KB 0.8 s + Shazam 3.8 s (fonda), tugma bosilganda tayyor |
| Shu ro'yxatda `1`, `2`, `3` | yuklash 5–21 s + yuborish | fayl tayyor (0 ms) + yuborish; kanal bilan file_id |
| Xuddi shu video 1 oydan keyin + tugma | Shazam qaytadan | Shazam'siz, darhol |
| 100 kishi bir xil link | 100 marta yuklash | 1 marta yuklash |
| Bir xil so'z bot qayta yoqilgandan keyin | qayta qidiruv ~1 s | bazadan 0 ms (24 soat) |

Fondagi tayyorlash (o'lchov): 10 ta variant 0.9 s, 3 ta audio 15.9 s. Foydalanuvchi bu vaqtda hech narsa
kutmaydi.

- **Eng sekin qism — uy internetidan Telegram'ga yuborish:** 2–5 s, ba'zan 45–53 s (logdan). Telegram va
  YouTube'gacha har bir yangi ulanish ~0.5 s (Yevropadagi serverda 1–10 ms). Kompyuter ham band:
  protsessor ~90%, bo'sh xotira ~0.6 GB. Serverda (8-bosqich) bular yo'qoladi.
- **1 soniya** ichida faqat quyidagilar bo'la oladi: matndan ro'yxat, sahifalar, avval yuborilgan
  qo'shiq yoki link (Telegram keshi), serverda oldindan yuklangan qo'shiq. YouTube'dan birinchi marta
  yuklash va Shazam hech bir botda 1 soniya emas.
- Bot yoqilganda Instagram, YouTube qidiruvi, qo'shiq yuklash va Pinterest aloqalari **fonda** oldindan
  tayyorlanadi (~10–15 s). Shu vaqt ichida kelgan birinchi so'rov biroz sekinroq bo'lishi mumkin.
- yt-dlp obyektlari ochiq saqlanadi (`bot/services/ydl_pool.py`). 5 daqiqadan ko'p ishlatilmagani yoki
  xato bergani yopiladi va yangisi ochiladi: kompyuter uyqudan turgandan keyin o'lik ulanish ishlatilmaydi.
- **Qayta urinish:** tarmoq xatosi yoki javob kelmasa (bitta urinish 30–45 s), bot yangi ulanish bilan
  yana 1 marta urinadi. Bu ham bo'lmasa (yoki sayt vaqtincha "ruxsat bermadi" desa), 10 va 30 soniyadan
  keyin butun yuklash qaytadan sinaladi (jami 3 marta). Urinishning o'zi 3 daqiqadan uzoq cho'zilgan
  bo'lsa, qayta urinilmaydi.
- **Shazam** daqiqasiga bir necha so'rovdan ko'pini rad etadi (429, bitta IP uchun), 429 dan keyin bir necha
  daqiqa "dam oldiradi" (2026-12-10 logida 11:50, 12:05 da 429, 12:21 da javob 11.8 s). Bot odamni
  kutdirmaydi: "Shazam band, o'zim urinaman" deydi va javobni 1–7 daqiqada o'sha xabarga yozadi.
  **Ko'p foydalanuvchi uchun tekin Shazam yetmaydi:** pullik aniqlash xizmati (AudD, ACRCloud) kerak
  bo'ladi — bu egasining qarori. Har bir fayl bir marta eshitilgani uchun mashhur videolar chegarani yemaydi.
- **Telegram chegarasi:** bitta chatga ~1 xabar/soniya, hammaga ~30 xabar/soniya. Telegram "sekinroq" desa
  (30 s gacha kutish), bot kutib qayta yuboradi; xato chiqmaydi.
- **YouTube va TikTok videodagi qo'shiq nomi:** 2026-12-10 da uy internetida sinaldi: 3 ta YouTube musiqa
  videosida yt-dlp qo'shiq nomini bermadi, TikTok uy Wi-Fi'sida umuman ochilmadi. Shuning uchun hozircha
  Instagram va YouTube videolarida asosiy yo'l — Shazam.
- **Nega 50 MB?** Oddiy Telegram botlari 50 MB dan katta fayl yubora olmaydi (Telegram qoidasi). Shuning
  uchun bot avval 1080p ni, sig'masa 720p, 480p ni o'zi tanlaydi. Chegarani 2000 MB gacha ochishning tekin
  yo'li bor — Telegram'ning "Local Bot API Server" dasturi (botdan tashqari yana bitta doimiy dastur,
  my.telegram.org dan alohida kalit kerak). Serverga qo'yishda (8-bosqich) qilish qulay; hozir qilinmagan.
- **Katta video** 50 MB ga sig'masa, xato o'rniga ovozi (M4A) yuboriladi: "📦 Video 50 MB dan
  katta. Ovozini yuboryapman...". 2026-12-10 dan bu **har qanday saytda** (avval faqat YouTube'da);
  muqova faqat YouTube'da bo'ladi. Ovozi ham sig'masa (~50 daqiqadan uzun) yoki saytda alohida ovoz
  bo'lmasa, "juda katta" deydi. Instagram/Facebook'da haqiqiy sinov hali bo'lmadi (2026-12-10 da
  Instagram bu tarmoqdan SSL xatosi bilan ochilmadi).
- Qo'shiq yuklashda YouTube'ning JS tekshiruvi (deno) eng sekin qism. Tayyorlangan pleyer kodi keshlanadi
  (`tmp/yt-cache`, bot har yoqilganda tozalanadi). Bu yt-dlp'ning **hujjatlashtirilmagan** ichki
  sozlamasi: yt-dlp yangilanib u yo'qolsa, logda ogohlantirish chiqadi va
  `test_player_cache_switch_exists_in_installed_ytdlp` testi tushadi. Bot ishlayveradi, faqat ~4 s sekinroq.
- **Kompyuter uxlasa, bot ham uxlaydi:** 2026-12-10 da 09:17–10:50 oralig'idagi xabarlarga javob
  kechikdi. Bot uyda ishlasa, noutbuk qopqog'i yopilganda uxlamaydigan qiling (zaryadga ulangan holda):
  `powercfg /setacvalueindex SCHEME_CURRENT SUB_BUTTONS LIDACTION 0`, keyin `powercfg /setactive SCHEME_CURRENT`.

### Qo'shiq topish haqida bilib qo'ying

- **Shazam** (shazamio kutubxonasi) norasmiy va tekin. Qisqa vaqtda juda ko'p so'rov yuborilsa,
  Shazam vaqtincha rad etadi. Shunda bot "Shazam hozir band" deydi va o'zi keyinroq qayta so'raydi.
  Kutayotganlar 200 tadan oshsa, yangilariga "Qo'shiq aniqlash xizmati hozir javob bermadi" deydi.
- **Hech qachon topilmaydigan holatlar** (halol cheklov): yozuvda faqat gap yoki muallifning o'z ovozi bo'lsa,
  qo'shiq Shazam bazasida umuman bo'lmasa va fayl nomi ham hech narsa demasa — bot "topilmadi" deydi va
  qo'shiq nomini yoki bir qatorini yozishni so'raydi.
  **Tekshirilgan (2026-12-10, 22:46):** "topilmadi" degani bot buzilgan degani emas. Ma'lum qo'shiq
  (Semicenk — Herkes Gibisin) parchasini Shazam 2.7 s da topdi; xuddi ovozli xabar formatida (OGG Opus,
  14 s) bot o'z yo'li bilan 2.1 s da topdi. Topilmagan Instagram reel'ining ovozi (14.9 s, baland) esa
  oddiy holda ham, tezligi x0.8 va x1.25 qilinganda ham Shazam'da yo'q chiqdi: bunday TikTok/Reels
  "edit"lari va remikslarini Shazam ilovasi ham tanimaydi (bot Shazam'ning o'z serverini ishlatadi).
  Ovozli xabar uchun: musiqa telefon mikrofoniga yaqin va baland bo'lsin, gap va shovqin kam bo'lsin.
- **Genius** matn qidiruvi tokensiz, ochiq yo'l orqali ishlaydi. O'zbekcha qo'shiqlar ham ko'p.
  Juda mashhur qo'shiqlarda Genius ba'zan asl qo'shiq o'rniga uning coverini beradi
  (masalan, Adele "Hello" uchun faqat boshqa ijrochilarning "Hello"si chiqdi). Qo'shiq nomi to'g'ri bo'ladi.
- Server IP manzillarida Genius bloklashi mumkin: serverda qayta tekshiramiz.
- Gemini bitta odam uchun kuniga 20 marta so'raladi (bepul limit tugab qolmasin).

## Guruhda

Bot guruhda faqat Instagram, YouTube, TikTok, Pinterest, Facebook linklariga javob beradi: video guruhning
o'ziga, linkka javob bo'lib keladi, ostidagi tugmalarni guruhdagi istalgan odam bosishi mumkin. Oddiy gaplar,
ovozli xabarlar, buyruqlar va boshqa linklarga bot aralashmaydi. Guruhga qo'shilganda salom yozadi.

Buning uchun bot guruhdagi xabarlarni ko'rishi kerak. **Bir marta, o'zingiz qilasiz:**

1. Telegram'da **@BotFather** ga yozing: `/mybots` → botingiz → **Bot Settings** → **Group Privacy** →
   **Turn off**.
2. Bot allaqachon guruhda bo'lsa — guruhdan chiqarib, qayta qo'shing (sozlama shundan keyin ishlaydi).

Yoki botni guruhda **admin** qiling — shunda ham ko'radi. Bot yoqilganda logda yoziladi: "bot guruhdagi
linklarni ko'radi" yoki "Group Privacy yoqilgan". 2026-12-10 kechqurun tekshirildi: Group Privacy hali yoqilgan.
**Sinalmagan:** haqiqiy guruhdagi to'liq yo'l (testlarda soxta Telegram bilan sinalgan).

## Muammo chiqsa

| Ekranda | Sababi va yechimi |
|---|---|
| `BOT_TOKEN: yozilmagan` | `.env` yo'q yoki token yozilmagan. 4-qadamni bajaring. |
| `BOT_TOKEN: Value error, token ko'rinishi noto'g'ri` | Token to'liq nusxalanmagan yoki ortiqcha belgi bor. Qayta nusxalang. |
| `BOT_TOKEN noto'g'ri yoki bekor qilingan` | Telegram tokenni qabul qilmadi. BotFather'dan yangisini oling. |
| `TelegramConflictError` | Bot ikki joyda bir vaqtda ishga tushgan. Ortiqcha oynani yoping. |
| Bot javob bermayapti | Ishga tushirgan oynangiz ochiqmi? Unda xato yozuvi bormi? |
| Bot "o'zi to'xtadi" | Logda oxirida `Polling stopped` va `Bot to'xtatildi` bo'lsa — oynada Ctrl+C bosilgan (endi 2 marta bosish kerak). Hech narsa yozilmagan bo'lsa — oyna yopilgan. Logni ikkinchi oynada ko'ring. |
| `Ctrl+C bosildi: bot ishlashda davom etadi` (logda) | Bot oynasida bir marta Ctrl+C bosildi. To'xtatmoqchi bo'lsangiz — 3 soniya ichida yana bosing. |
| Guruhda linkka javob bermaydi | BotFather'da Group Privacy o'chirilmagan yoki bot admin emas ("Guruhda" bo'limi). Oddiy gaplarga javob bermasligi — to'g'ri. |
| `Qo'shiq aniqlash xizmati hozir javob bermadi` | Shazam'ni kutayotganlar juda ko'p yoki Shazam o'zgardi. Kuting; takrorlansa: `.\.venv\Scripts\python.exe -m pip install -U shazamio` |
| `Shazam bir necha daqiqadan beri javob bermayapti` | Shazam 7 daqiqa davomida 429 berdi. Ko'p takrorlansa — tekin chegara yetmayapti. |
| `INSTAGRAM_COOKIES dagi fayl topilmadi` (logda) | `.env` dagi manzil noto'g'ri yoki fayl saqlanmagan. 4-bo'limdagi "Instagram akkaunti". |
| `Instagram akkaunt bilan ham bermadi` (logda) | Post o'chirilgan/yopiq yoki cookie eskirgan. Cookie'ni qayta saqlang. |
| Testlarda `No space left on device` | C: disk to'lgan. Joy bo'shating yoki testni D: dagi vaqtinchalik papka bilan ishga tushiring: `$env:TMP="D:\✈️\tmp\t"; .\.venv\Scripts\python.exe -m pytest --basetemp D:\✈️\tmp\pytest` |
| `Gemini taxmini o'chiq` (logda) | `.env` da `GEMINI_API_KEY` yoki `GEMINI_MODEL` bo'sh. 3- va 4-qadam. |
| `deno topilmadi` (logda) | Deno o'rnatilmagan yoki terminal eski. Yangi terminal oching; bo'lmasa 1-qadam. |
| `SSL sertifikati mos kelmadi — tarmoq filtri` (logda) | Kompyuter internetida sayt to'silgan (masalan, DNS filtri). "Yuklash haqida bilib qo'ying" bo'limidagi Instagram qatori. |
| Sayt yuklamay qo'ydi | yt-dlp'ni yangilang (7-qadam). Rasmlar yuklanmasa, gallery-dl'ni ham: `.\.venv\Scripts\python.exe -m pip install -U gallery-dl` |
