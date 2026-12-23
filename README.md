# Telegram Auto Reply Bot — Gendigital.id

Asisten layanan pelanggan Telegram resmi **Gendigital.id — Solusi Aplikasi Digital** berbasis Python (`python-telegram-bot`) dengan menu interaktif Inline Keyboard, alur konsultasi bertahap (tiket SQLite), *human handoff* + *admin reply bridge*, *rule-based engine*, serta dukungan AI opsional berbasis *knowledge base*.

Melayani berbagai kalangan: pelaku usaha/UMKM, instansi pemerintah maupun swasta, mahasiswa/riset, komunitas, dan umum.

## Fitur Utama

- **Menu Interaktif & Deep-Link:** Inline Keyboard lengkap (`Mulai Konsultasi Gratis`, `Layanan Kami`, `Portofolio Proyek`, `Promo Aktif`, `FAQ & Cara Kerja`, `Bicara dengan Tim`) dengan `edit_message_text` rapi, efek *typing*, dan dukungan deep-link (`/start promo_konsultasi`, `/start proj_hpp`, `/start konsultasi`).
- **Formulir Konsultasi 4 Langkah & Tiket SQLite:** Guided intake (Kalangan → Kebutuhan → Ringkasan → Kontak) menghasilkan kode tiket unik `GD-YYYY-XXXX` dan kartu notifikasi ke admin.
- **Human Handoff & Admin Reply Bridge:** Admin cukup menekan **Reply** pada kartu notifikasi/tiket di Telegram (atau memakai `/reply`) untuk membalas pelanggan secara langsung dan otomatis menjeda auto-reply (`human_active`), lengkap dengan tombol `Tandai Ditangani` dan `Tutup & Aktifkan Bot`.
- **HTML-Safe & Anti-Spam:** Seluruh balasan menggunakan `ParseMode.HTML` dengan `html.escape`, pemecah pesan aman (< 4.096 karakter), *rate limiting*, *fallback cooldown*, pengecekan jam operasional WIB (`Asia/Jakarta`), dan penanganan lampiran non-teks yang ramah.
- **Knowledge Base & Guardrail AI Opsional:** Berbasis [knowledge_base.md](app/config/knowledge_base.md) untuk mencegah jawaban mengarang harga/durasi/klien.
- **Siap Produksi 24/7:** Preflight check (`--check`), rotasi log aman (redaksi token & API key), `Dockerfile`, `docker-compose.yml`, dan `systemd` service untuk VPS / Oracle Cloud Always Free.

## Instalasi Lokal

1. **Buat dan aktifkan virtual environment**
   ```powershell
   python -m venv venv
   .\venv\Scripts\Activate.ps1
   ```
2. **Install dependency**
   ```bash
   pip install -r requirements.txt
   ```
3. **Konfigurasi Environment**
   ```powershell
   Copy-Item .env.example .env
   ```
   Isi `TELEGRAM_BOT_TOKEN` dari `@BotFather` dan `ADMIN_IDS` (Telegram User ID admin).

### Referensi Variabel Environment (`.env`)

| Variabel | Default | Keterangan |
|---|---|---|
| `TELEGRAM_BOT_TOKEN` | *(wajib)* | Token bot dari `@BotFather`. |
| `APP_ENV` | `development` | `development` / `production`. |
| `LOG_LEVEL` | `INFO` | `DEBUG`, `INFO`, `WARNING`, `ERROR`, `CRITICAL`. |
| `LOG_FILE` | *(kosong)* | File log dengan rotasi otomatis 5 MB × 3 (misal `logs/bot.log`). |
| `BRAND_NAME` | `Gendigital.id` | Nama brand pada sapaan & status bot. |
| `WEBSITE_URL` | `https://gendigital-web.gendigital-id.workers.dev/` | Tautan website resmi. |
| `CONTACT_TELEGRAM_URL` | `https://t.me/gendigital_id` | Tautan kontak Telegram tim. |
| `BUSINESS_HOURS_START` | `08:00` | Jam mulai operasional tim (`HH:MM`). |
| `BUSINESS_HOURS_END` | `20:00` | Jam selesai operasional tim (`HH:MM`). |
| `TIMEZONE` | `Asia/Jakarta` | Zona waktu operasional & tampilan timestamp. |
| `ADMIN_IDS` | *(kosong)* | Telegram User ID admin, pisahkan koma. |
| `ADMIN_NOTIFY_GROUP_ID` | *(kosong)* | Opsional: ID grup admin tujuan notifikasi & reply bridge. |
| `NOTIFY_ADMIN_ON_MESSAGE` | `true` | Kirim notifikasi ke admin setiap ada pesan masuk non-admin. |
| `DATABASE_PATH` | `data/bot.db` | Path file database SQLite. |
| `RATE_LIMIT_MAX_MESSAGES` | `10` | Batas pesan per pengguna dalam satu window. |
| `RATE_LIMIT_WINDOW_SECONDS` | `60` | Durasi window rate limiting (detik). |
| `FALLBACK_COOLDOWN_SECONDS` | `90` | Jeda minimal antar balasan fallback agar tidak spam. |
| `AI_ENABLED` | `false` | Aktifkan *fallback* AI opsional (`true` / `false`). |
| `AI_API_KEY` | *(kosong)* | API key provider AI *OpenAI-compatible*. |
| `AI_MODEL` | `gpt-4o-mini` | Model AI yang dipakai. |
| `AI_API_BASE_URL` | `https://api.openai.com/v1` | Endpoint *OpenAI-compatible*. |
| `KNOWLEDGE_BASE_PATH` | `app/config/knowledge_base.md` | File fakta resmi untuk guardrail AI. |

## Menjalankan Bot & Pengujian

```bash
# Preflight check (validasi .env, migrasi SQLite idempoten, & wiring)
python -m app.main --check

# Menjalankan bot (Long Polling)
python -m app.main

# Menjalankan seluruh unit & integration test
pytest -v
```

## Daftar Perintah Bot

**Perintah Pengguna:**
- `/start` — Sapaan, menu utama Inline Keyboard, & dukungan deep-link (`promo_konsultasi`, `proj_hpp`, `konsultasi`, `layanan`).
- `/menu` — Membuka kembali menu utama & mengaktifkan mode bot.
- `/batal` — Membatalkan pengisian formulir konsultasi yang sedang berjalan.
- `/help` — Panduan perintah & jam operasional.
- `/status` — Status operasional bot, aturan aktif, AI, dan uptime.
- `/about` — Informasi Gendigital.id & versi bot.
- `/hapusdata` — Mengajukan permintaan penghapusan data ke tim admin.

**Perintah Admin** *(khusus Telegram User ID di `ADMIN_IDS` / `admin_users`)*:
- `/admin` — Ringkasan seluruh perintah admin.
- `/leads [status|jumlah]` — Daftar tiket konsultasi (`new`, `in_review`, `replied`, `closed`).
- `/inbox [jumlah]` — Pesan masuk terbaru (waktu WIB & mode sesi).
- `/reply <user_id|ticket_code> <pesan>` — Balas pelanggan manual & jeda auto-reply (`human_active`).
- `/pause <user_id>` / `/resume <user_id>` — Jeda atau aktifkan kembali auto-reply untuk pengguna tertentu.
- `/stats` — Statistik pengguna, percakapan, tiket, aturan, & error.
- `/rules`, `/addrule`, `/togglerule`, `/delrule`, `/errors` — Manajemen aturan & pemantauan error.

## Deployment Produksi

Lihat panduan lengkap deployment 24/7 menggunakan **Docker Compose** atau **VPS Linux (`systemd`)** di [DEPLOYMENT.md](DEPLOYMENT.md).
