# Botni serverga qo'yish (24/7)

Server: **Oracle Cloud Always Free**, ARM protsessorli kompyuter, Ubuntu tizimi.
Bot u yerda Docker ichida ishlaydi va kompyuteringiz o'chiq bo'lsa ham 24/7 ishlaydi.

Kompyuteringizdagi buyruqlar `powershell` deb belgilangan. Ularni `D:\✈️` papkasida ochilgan PowerShell'da ishlating.
Serverdagi buyruqlar `bash` deb belgilangan. Ularni serverga ulangan oynada ishlating (3-qadam).

## Boshlashdan oldin bilib qo'ying

- **Karta kerak.** Oracle ro'yxatdan o'tishda karta bilan tasdiqlaydi: Visa yoki Mastercard
  (kredit karta yoki kredit karta kabi ishlaydigan debet karta). Virtual, bir martalik va oldindan
  to'lanadigan (prepaid) kartalar qabul qilinmaydi.
  - Kartadan kichik summa vaqtincha "ushlab turiladi" va bir necha kunda qaytadi.
  - Oracle'ning rasmiy javobiga ko'ra, Always Free doirasida pul yechilmaydi.
  - Ba'zi foydalanuvchilar muammo bo'lganini yozgan, shuning uchun keyin bank tarixini tekshiring.
- **"Upgrade" / "Pay As You Go" ni bosmang.** Shunda pul yechilishi mumkin bo'ladi. Oracle shuni
  so'rasa, avval menga ayting.
- **Bepul limit 2026-yilda kamaygan.** Yangiliklarga ko'ra, endi ARM serverlar uchun jami
  2 protsessor (OCPU) va 12 GB xotira bepul. Biz 1 OCPU va 6 GB olamiz: bot uchun bu yetarli.
- **Bekor turgan server.** Oracle uzoq vaqt deyarli ishlamay turgan bepul serverni qaytarib olishi
  mumkin. Rasmiy qoida: 7 kun davomida protsessor 20% dan kam ishlasa. Shuning uchun zaxira nusxalarni
  vaqti-vaqti bilan kompyuteringizga ham yuklab oling (7-qadam).
- **Serverning IP manzili.** YouTube va Instagram ba'zan katta server markazlaridan keladigan
  so'rovlarni cheklaydi. Bot buni aylanib o'tmaydi: proksi ham, akkauntga kirish ham yo'q.
  Ishlash-ishlamasligini faqat serverda sinab bilamiz.
- **Ikki bot bir vaqtda ishlamaydi.** Serverdagi bot ishga tushgach, kompyuterdagi botni yoqmang.
  Bitta token bilan ikkalasi ishlasa, Telegram xato beradi.

## 1. Oracle hisobini ochish

1. <https://www.oracle.com/cloud/free/> sahifasida **Start for free** ni bosing.
2. Email, ism va davlatni yozing (Country: Uzbekistan).
3. **Home Region** ni tanlang. Keyin uni **o'zgartirib bo'lmaydi**, bepul server faqat shu hududda
   ochiladi. Yevropadagi hududlardan birini tanlang, masalan **Germany Central (Frankfurt)**:
   O'zbekistonga ham, Telegram serverlariga ham yaqin.
4. Kartani kiriting va tasdiqlang. Bu qadamni faqat o'zingiz bajarasiz.
5. "Account is ready" degan xat kelishini kuting (bir necha daqiqadan bir necha soatgacha).

## 2. Server yaratish

1. Oracle Cloud'ga kiring. Menyudan **Compute → Instances → Create instance** ni oching.
2. **Name**: `hammasi-bittada`.
3. **Image**: **Change image → Ubuntu → Canonical Ubuntu 24.04** ni tanlang.
4. **Shape**: **Change shape → Ampere → VM.Standard.A1.Flex** ni tanlang. **1 OCPU** va **6 GB** qo'ying.
   Yonida "Always Free-eligible" yozuvi bo'lishi kerak.
5. **Networking**: o'zgartirmang. **Assign a public IPv4 address** yoqilgan bo'lsin.
6. **Add SSH keys**: **Generate a key pair for me** ni tanlang va **Save private key** ni bosing.
   Bu fayl serverning kaliti. Uni hech kimga bermang va yo'qotmang.
7. **Create** ni bosing. Holat **Running** bo'lgach, **Public IP address** ni (masalan
   `141.147.10.20`) nusxalab oling. Quyida `SERVER_IP` o'rniga shuni yozasiz.

"Out of capacity" yoki "Out of host capacity" xatosi chiqsa, Oracle'da bo'sh ARM server qolmagan.
Boshqa **Availability domain** ni tanlang yoki bir necha soatdan keyin qayta urinib ko'ring.

## 3. Kompyuterdan serverga ulanish

Kalitlar uchun papka yarating:

```powershell
New-Item -ItemType Directory -Force "$HOME\.ssh"
```

Yuklab olingan kalitni shu papkaga `oracle.key` nomi bilan ko'chiring. Fayl nomini o'zingiznikiga
almashtiring, masalan `ssh-key-2026-12-09.key`:

```powershell
Move-Item "$HOME\Downloads\ssh-key-2026-12-09.key" "$HOME\.ssh\oracle.key"
```

Kalitni faqat o'zingiz o'qiy oladigan qiling (aks holda ssh uni ishlatmaydi):

```powershell
icacls "$HOME\.ssh\oracle.key" /inheritance:r /grant:r "$($env:USERNAME):R"
```

Serverga ulaning (`SERVER_IP` o'rniga serveringiz manzilini yozing):

```powershell
ssh -i "$HOME\.ssh\oracle.key" ubuntu@SERVER_IP
```

Birinchi marta `Are you sure you want to continue connecting` deb so'raydi: `yes` deb yozing.
Oynada `ubuntu@hammasi-bittada:~$` chiqsa, siz serverdasiz. Chiqish uchun: `exit`.

## 4. Serverga Docker o'rnatish

Serverga ulangan oynada quyidagilarni bittadan ishlating. Bu Docker'ning rasmiy o'rnatish usuli.

Paketlar ro'yxatini yangilash va kerakli vositalarni o'rnatish:

```bash
sudo apt update && sudo apt install -y ca-certificates curl
```

Docker'ning imzo kalitini yuklab olish:

```bash
sudo install -m 0755 -d /etc/apt/keyrings && sudo curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc && sudo chmod a+r /etc/apt/keyrings/docker.asc
```

Docker manbasini tizimga qo'shish (hammasini birga nusxalang):

```bash
sudo tee /etc/apt/sources.list.d/docker.sources <<EOF
Types: deb
URIs: https://download.docker.com/linux/ubuntu
Suites: $(. /etc/os-release && echo "${UBUNTU_CODENAME:-$VERSION_CODENAME}")
Components: stable
Architectures: $(dpkg --print-architecture)
Signed-By: /etc/apt/keyrings/docker.asc
EOF
```

Docker'ni o'rnatish:

```bash
sudo apt update && sudo apt install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
```

Docker'ni `sudo` siz ishlatish uchun o'zingizni `docker` guruhiga qo'shing, keyin serverdan chiqing:

```bash
sudo usermod -aG docker $USER && exit
```

3-qadamdagi `ssh` buyrug'i bilan qayta ulaning va Docker ishlashini tekshiring
(`Hello from Docker!` chiqishi kerak):

```bash
docker run --rm hello-world
```

## 5. Botni serverga yuborish

Avval kompyuteringizdagi botni to'xtating (bot oynasida **Ctrl+C**).

Kompyuteringizda bot kodini bitta arxivga yig'ing (`D:\✈️` papkasida):

```powershell
tar -czf bot.tar.gz --exclude=__pycache__ bot scripts requirements.txt Dockerfile docker-compose.yml .dockerignore
```

Arxivni, `.env` faylini va bazani serverga yuboring. Baza foydalanuvchilarning tilini va keshni saqlaydi:

```powershell
scp -i "$HOME\.ssh\oracle.key" bot.tar.gz .env data\bot.db ubuntu@SERVER_IP:~/
```

Serverda papkalarni yarating va arxivni oching:

```bash
mkdir -p ~/bot/data ~/bot/logs && tar -xzf ~/bot.tar.gz -C ~/bot && rm ~/bot.tar.gz
```

`.env` va bazani joyiga qo'ying. `.env` ni faqat o'zingiz o'qiy oladigan qiling va Windows'ning
qator oxiridagi ortiqcha belgilarni olib tashlang:

```bash
mv ~/.env ~/bot/.env && chmod 600 ~/bot/.env && sed -i 's/\r$//' ~/bot/.env && mv ~/bot.db ~/bot/data/bot.db
```

## 6. Ishga tushirish

Botni yig'ib, ishga tushiring. Birinchi marta 5–10 daqiqa oladi:

```bash
cd ~/bot && docker compose up -d --build
```

Loglarni kuzating. `Start polling` chiqsa, bot ishlayapti. Ko'rishdan chiqish uchun **Ctrl+C** bosing,
bot baribir ishlashda davom etadi:

```bash
docker compose logs -f
```

Avtomatik ishlarni yoqing: har kuni bazaning zaxira nusxasi, har hafta yt-dlp va gallery-dl'ni yangilash:

```bash
bash scripts/install-cron.sh
```

Endi Telegram'da botga YouTube, Instagram, Facebook, Pinterest linklarini, audio va qo'shiq so'zlarini
yuborib sinab ko'ring.

Hech qanday port ochish shart emas: bot Telegram'ga o'zi ulanadi.

## 7. Kundalik ishlar

Bularni serverda `cd ~/bot` dan keyin ishlating.

| Nima qilish kerak | Buyruq |
|---|---|
| Bot ishlayaptimi? | `docker compose ps` |
| Oxirgi loglar | `tail -n 50 logs/bot.log` |
| Avtomatik ishlar logi | `tail -n 50 logs/cron.log` |
| Qayta ishga tushirish | `docker compose restart` |
| To'xtatish | `docker compose down` |
| Yoqish | `docker compose up -d` |
| yt-dlp'ni hozir yangilash | `bash scripts/update.sh` |
| Hozir zaxira nusxa olish | `bash scripts/backup.sh` |

Zaxira nusxalarni kompyuteringizga yuklab olish (kompyuterda ishlating, `server-backups` papkasiga tushadi):

```powershell
scp -i "$HOME\.ssh\oracle.key" -r ubuntu@SERVER_IP:~/bot/data/backups .\server-backups
```

**Bot kodini yangilash.** Kodga o'zgartirish kiritilgach, 5-qadamdagi `tar` va `scp` buyruqlarini
ishlating. `scp` da `.env` va `data\bot.db` ni yozmang, faqat `bot.tar.gz` ni yuboring. Keyin serverda:

```bash
cd ~/bot && rm -rf bot scripts && tar -xzf ~/bot.tar.gz -C ~/bot && rm ~/bot.tar.gz && docker compose up -d --build
```

## Muammo chiqsa

| Nima ko'rinyapti | Sababi va yechimi |
|---|---|
| `Permission denied (publickey)` | Kalit yoki foydalanuvchi noto'g'ri. Kalit `$HOME\.ssh\oracle.key` da va foydalanuvchi `ubuntu` bo'lsin. |
| `UNPROTECTED PRIVATE KEY FILE` | 3-qadamdagi `icacls` buyrug'ini ishlating. |
| `Out of capacity` | Oracle'da bo'sh ARM server yo'q. Boshqa Availability domain'ni tanlang yoki keyinroq urinib ko'ring. |
| `permission denied while trying to connect to the Docker daemon` | `usermod` dan keyin serverdan chiqib, qayta ulanmagansiz. |
| Logda `Conflict: terminated by other getUpdates request` | Kompyuterdagi bot ham ishlayapti. Uni to'xtating. |
| Logda `PermissionError` va `/app/data` | Serverda ishlating: `sudo chown -R 1000:1000 ~/bot/data ~/bot/logs`, keyin `docker compose restart`. |
| Logda `BOT_TOKEN` xatosi | `.env` serverga to'g'ri ko'chmagan. 5-qadamdagi `sed` bilan tugaydigan buyruqni qayta ishlating. |
| Logda `Sign in to confirm you're not a bot` | YouTube server manzilini cheklagan. Biz buni aylanib o'tmaymiz: menga ayting. |
| Logda Instagram `login required` yoki `rate-limit` | Instagram server manzilini cheklagan. Menga ayting. |

Oracle hisobi ochilmasa, menga ayting: o'shanda arzon serverlarni hozirgi narxlari bilan topib beraman.
