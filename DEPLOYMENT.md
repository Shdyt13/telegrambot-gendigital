# Panduan Deployment & Produksi

Dokumen ini menjelaskan cara menjalankan **Telegram Auto Reply Bot** secara berkelanjutan (24/7) di lingkungan produksi menggunakan **Docker Compose** atau **VPS Linux (`systemd`)**.

---

## 1. Persiapan Environment Produksi

1. Salin `.env.example` menjadi `.env`:
   ```bash
   cp .env.example .env
   ```
2. Atur nilai berikut di `.env`:
   ```env
   TELEGRAM_BOT_TOKEN=<token_dari_BotFather>
   APP_ENV=production
   LOG_LEVEL=INFO
   LOG_FILE=logs/bot.log
   ADMIN_IDS=<telegram_user_id_admin>
   DATABASE_PATH=data/bot.db
   ```
3. Jalankan *preflight check* sebelum deploy untuk memastikan konfigurasi & database valid:
   ```bash
   python -m app.main --check
   ```

---

## 2. Opsi A — Deployment dengan Docker Compose (Direkomendasikan)

Pastikan Docker dan Docker Compose sudah terpasang di server.

```bash
docker compose up -d --build
```

Perintah operasional harian:
- Lihat log secara live:
  ```bash
  docker compose logs -f
  ```
- Restart bot:
  ```bash
  docker compose restart
  ```
- Hentikan bot:
  ```bash
  docker compose down
  ```

Data SQLite (`./data`) dan file log (`./logs`) terpasang sebagai *bind mount* sehingga tetap aman saat container dibangun ulang atau direstart.

---

## 3. Opsi B — Deployment di VPS Linux dengan `systemd`

1. Clone repository ke `/opt/telegram-auto-reply-bot`:
   ```bash
   cd /opt
   git clone <url-repo-anda> telegram-auto-reply-bot
   cd telegram-auto-reply-bot
   ```
2. Buat virtual environment & install dependency:
   ```bash
   python3 -m venv venv
   ./venv/bin/pip install -r requirements.txt
   ```
3. Siapkan `.env` dan uji dengan:
   ```bash
   ./venv/bin/python -m app.main --check
   ```
4. Pasang service `systemd` dari template `deploy/telegram-auto-reply-bot.service` (sesuaikan `User` bila bukan `ubuntu`):
   ```bash
   sudo cp deploy/telegram-auto-reply-bot.service /etc/systemd/system/
   sudo systemctl daemon-reload
   sudo systemctl enable --now telegram-auto-reply-bot
   ```
5. Pantau status & log:
   ```bash
   sudo systemctl status telegram-auto-reply-bot
   sudo journalctl -u telegram-auto-reply-bot -f
   ```

---

## 4. Backup & Pemulihan Database SQLite

Backup database secara berkala (dapat dijadwalkan dengan `cron`):
```bash
cp data/bot.db "data/backup_bot_$(date +%Y%m%d_%H%M%S).db"
```

Atau menggunakan SQLite online backup agar aman saat bot sedang berjalan:
```bash
sqlite3 data/bot.db ".backup 'data/backup_bot.db'"
```

---

## 5. Checklist Keamanan Produksi

- [ ] File `.env` tidak di-commit ke Git dan hak akses file dibatasi (`chmod 600 .env`).
- [ ] `TELEGRAM_BOT_TOKEN` dan `AI_API_KEY` (jika dipakai) hanya disimpan melalui environment variables.
- [ ] `ADMIN_IDS` hanya berisi Telegram User ID administrator yang sah.
- [ ] Container Docker berjalan sebagai non-root user (`botuser`).
- [ ] Backup rutin `data/bot.db` sudah disiapkan.
- [ ] Pemantauan error aktif melalui log / perintah admin `/errors` dan `/stats`.
