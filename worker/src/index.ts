/**
 * Cloudflare Worker + D1 Webhook for Gendigital.id Telegram Auto Reply Bot.
 * Feature-parity with the Python implementation:
 * - HTML-safe formatting, chunking, typing indicator, edit_message_text fallback
 * - Inline Keyboard menus + /start deep-links + /menu + /batal + /hapusdata
 * - 4-step Guided Consultation Intake -> GD-YYYY-XXXX tickets in D1
 * - Human Handoff (human_active) + Admin Reply Bridge + action buttons
 * - Admin commands (/admin, /stats, /inbox, /leads, /reply, /pause, /resume, /rules, /addrule, /togglerule, /delrule)
 * - Rule engine (seeded to D1), fallback cooldown, WIB business hours, attachment handling
 */

interface D1PreparedStatement {
  bind(...values: unknown[]): D1PreparedStatement;
  first<T = Record<string, unknown>>(colName?: string): Promise<T | null>;
  all<T = Record<string, unknown>>(): Promise<{ results: T[] }>;
  run(): Promise<{ success: boolean; meta: { changes?: number; last_row_id?: number } }>;
}

interface D1Database {
  prepare(query: string): D1PreparedStatement;
}

export interface Env {
  DB: D1Database;
  TELEGRAM_BOT_TOKEN: string;
  WEBHOOK_SECRET_TOKEN: string;
  AI_API_KEY?: string;
  BRAND_NAME: string;
  WEBSITE_URL: string;
  CONTACT_TELEGRAM_URL: string;
  BUSINESS_HOURS_START: string;
  BUSINESS_HOURS_END: string;
  TIMEZONE: string;
  ADMIN_IDS: string;
  ADMIN_NOTIFY_GROUP_ID: string;
  NOTIFY_ADMIN_ON_MESSAGE: string;
  FALLBACK_COOLDOWN_SECONDS: string;
  AI_ENABLED: string;
  AI_MODEL: string;
  AI_API_BASE_URL: string;
}

interface TgUser {
  id: number;
  first_name?: string;
  last_name?: string;
  username?: string;
}

interface TgMessage {
  message_id: number;
  from?: TgUser;
  chat: { id: number; type?: string };
  text?: string;
  caption?: string;
  reply_to_message?: { message_id: number };
  photo?: unknown[];
  document?: { file_name?: string };
  voice?: unknown;
  audio?: unknown;
  video?: unknown;
  sticker?: unknown;
}

interface TgCallbackQuery {
  id: string;
  from: TgUser;
  data?: string;
  message?: TgMessage;
}

interface TgUpdate {
  update_id: number;
  message?: TgMessage;
  callback_query?: TgCallbackQuery;
}

interface InlineButton {
  text: string;
  callback_data: string;
}

interface InlineKeyboardMarkup {
  inline_keyboard: InlineButton[][];
}

interface UserSession {
  user_id: number;
  mode: string;
  current_step: string;
  draft_payload: Record<string, string>;
  entry_source: string;
  last_fallback_at: string | null;
}

interface TicketRow {
  id: number;
  ticket_code: string;
  user_id: number;
  username: string | null;
  full_name: string | null;
  segment: string;
  service_type: string;
  brief: string;
  contact_info: string;
  status: string;
  created_at: string;
}

interface RuleRow {
  id: number;
  rule_name: string;
  category: string;
  response_text: string;
  priority: number;
  is_active: number;
  keywords: string[];
}

const APP_VERSION = "2.0.0-cf-worker";
const ACCESS_DENIED =
  "Akses ditolak. Perintah ini hanya dapat dijalankan oleh administrator.";

const DEFAULT_FALLBACK =
  "Terima kasih atas pesan Anda. Saat ini saya belum menemukan jawaban otomatis " +
  "yang pas untuk pertanyaan tersebut.\n\n" +
  "Silakan pilih menu di bawah ini untuk melihat layanan kami, memulai konsultasi " +
  "gratis, atau terhubung langsung dengan tim Gendigital.id.";

const SEGMENT_LABELS: Record<string, string> = {
  umkm: "Pelaku Usaha / UMKM",
  instansi: "Instansi / Swasta",
  mahasiswa: "Mahasiswa / Riset",
  umum: "Komunitas / Umum",
};

const SERVICE_LABELS: Record<string, string> = {
  web: "Web App / Website / PWA",
  ai: "AI / Computer Vision / OCR",
  auto: "Otomasi Sistem (WA/PDF/Docker)",
  diskusi: "Diskusi Konsep Dulu",
};

const DEFAULT_SEED_RULES: Array<{
  rule_name: string;
  category: string;
  priority: number;
  keywords: string[];
  response_text: string;
}> = [
  {
    rule_name: "pricing",
    category: "promo_konsultasi",
    priority: 105,
    keywords: [
      "harga", "biaya", "tarif", "price", "pricelist", "berapa harganya",
      "penawaran", "promo", "konsultasi", "gratis", "diskusi",
    ],
    response_text:
      "<b>Konsultasi &amp; Informasi Estimasi Biaya</b>\n\n" +
      "Di <b>Gendigital.id</b>, estimasi biaya dan ruang lingkup disesuaikan dengan kebutuhan proyek Anda agar tetap tepat guna.\n\n" +
      "Saat ini tersedia <b>Konsultasi &amp; Diskusi Sistem Gratis</b> tanpa biaya awal untuk pelaku usaha, instansi, mahasiswa/riset, komunitas, maupun umum.\n\n" +
      "Silakan tekan tombol <b>Mulai Konsultasi Gratis</b> di bawah atau ketik /menu untuk mulai berdiskusi.",
  },
  {
    rule_name: "product",
    category: "layanan",
    priority: 95,
    keywords: [
      "layanan", "produk", "jasa", "web app", "website", "pwa", "ocr",
      "computer vision", "otomasi", "docker", "aplikasi", "katalog", "fitur",
    ],
    response_text:
      "<b>Layanan Gendigital.id — Solusi Aplikasi Digital</b>\n\n" +
      "Kami membantu berbagai kalangan (pelaku usaha, instansi, mahasiswa/riset, komunitas, hingga umum) melalui 3 pilar utama:\n\n" +
      "• <b>Web App, Website &amp; PWA</b> — sistem web responsif &amp; manajemen internal.\n" +
      "• <b>AI &amp; Computer Vision (OCR)</b> — pengolahan citra, ekstraksi dokumen, dan analitik cerdas.\n" +
      "• <b>Otomasi Sistem</b> — notifikasi WhatsApp, laporan PDF otomatis, bot, hingga Docker.\n\n" +
      "Gunakan tombol di bawah untuk melihat portofolio atau memulai konsultasi gratis.",
  },
  {
    rule_name: "portfolio",
    category: "portofolio",
    priority: 90,
    keywords: [
      "portofolio", "portfolio", "proyek", "project", "contoh",
      "hpp", "inventory", "sipadu", "benan",
    ],
    response_text:
      "<b>Portofolio Proyek Gendigital.id</b>\n\n" +
      "Beberapa proyek yang telah kami kembangkan antara lain:\n" +
      "• <b>HPP &amp; Pricing Smart</b> (Produk resmi)\n" +
      "• <b>Smart Inventory Management</b> (Produk resmi)\n" +
      "• <b>Sistem Monitoring Toko</b>\n" +
      "• <b>Comparative OCR Analysis</b>\n" +
      "• <b>SIPADU</b> (Sistem Pengaduan Masyarakat)\n" +
      "• <b>Benan Island Resort Booking</b> (Prototipe)\n\n" +
      "Tekan tombol <b>Portofolio Proyek</b> di menu untuk melihat tautan lengkapnya.",
  },
  {
    rule_name: "hours",
    category: "faq_alur",
    priority: 85,
    keywords: [
      "jam buka", "jam operasional", "buka jam berapa", "jadwal",
      "operasional", "cara kerja", "alur", "faq", "proses",
    ],
    response_text:
      "<b>FAQ &amp; Jam Operasional</b>\n\n" +
      "• <b>Alur Kerja:</b> Diskusi kebutuhan (gratis) → Perancangan konsep → Pengembangan bertahap → Uji coba &amp; serah terima.\n" +
      "• <b>Jam Operasional Tim:</b> 08.00–20.00 WIB.\n\n" +
      "Pesan atau formulir konsultasi di luar jam operasional tetap tercatat dan akan ditindaklanjuti oleh tim kami.",
  },
  {
    rule_name: "contact",
    category: "kontak_website",
    priority: 80,
    keywords: [
      "admin", "kontak", "cs", "customer service", "hubungi",
      "website", "situs", "link", "telegram",
    ],
    response_text:
      "<b>Kontak Resmi Gendigital.id</b>\n\n" +
      "• Website: https://gendigital-web.gendigital-id.workers.dev/\n" +
      "• Telegram Tim: https://t.me/gendigital_id\n\n" +
      "Anda juga bisa menekan tombol <b>Bicara dengan Tim</b> di menu untuk langsung terhubung dengan tim kami di chat ini.",
  },
  {
    rule_name: "privacy",
    category: "privasi_data",
    priority: 75,
    keywords: ["privasi", "hapus data", "hapusdata", "data saya", "keamanan data"],
    response_text:
      "<b>Privasi &amp; Penghapusan Data</b>\n\n" +
      "Riwayat interaksi Anda digunakan semata-mata untuk membantu pelayanan dan tindak lanjut konsultasi di Gendigital.id.\n\n" +
      "Jika Anda ingin mengajukan penghapusan data percakapan, silakan kirim perintah /hapusdata.",
  },
  {
    rule_name: "greeting",
    category: "sapaan",
    priority: 50,
    keywords: [
      "halo", "hai", "hi", "hello", "selamat pagi", "selamat siang",
      "selamat sore", "selamat malam", "assalamualaikum",
    ],
    response_text:
      "Halo juga! Selamat datang di <b>Gendigital.id — Solusi Aplikasi Digital</b>.\n\n" +
      "Ada yang bisa saya bantu hari ini? Anda bisa langsung menuliskan pertanyaan atau memilih menu di bawah ini.",
  },
  {
    rule_name: "thanks",
    category: "apresiasi",
    priority: 40,
    keywords: ["terima kasih", "makasih", "thanks", "thank you", "thx"],
    response_text:
      "Sama-sama, senang bisa membantu! Jika ada kebutuhan lain di kemudian hari, silakan ketik /menu kapan saja.",
  },
];

// ------------------------------------------------------------------
// Security, HTML, Time & Keyboard Helpers
// ------------------------------------------------------------------

function escapeHtml(val: unknown): string {
  if (val === null || val === undefined) return "";
  return String(val)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#x27;");
}

function splitChunks(text: string, maxLen = 3900): string[] {
  if (text.length <= maxLen) return [text];
  const chunks: string[] = [];
  let rem = text;
  while (rem.length > maxLen) {
    let idx = rem.lastIndexOf("\n\n", maxLen);
    if (idx <= 0) idx = rem.lastIndexOf("\n", maxLen);
    if (idx <= 0) idx = rem.lastIndexOf(" ", maxLen);
    if (idx <= 0) idx = maxLen;
    chunks.push(rem.slice(0, idx).trim());
    rem = rem.slice(idx).trim();
  }
  if (rem) chunks.push(rem);
  return chunks;
}

async function verifySecretToken(provided: string | null, expected: string): Promise<boolean> {
  if (!provided || !expected) return false;
  const enc = new TextEncoder();
  const [hashA, hashB] = await Promise.all([
    crypto.subtle.digest("SHA-256", enc.encode(provided)),
    crypto.subtle.digest("SHA-256", enc.encode(expected)),
  ]);
  const a = new Uint8Array(hashA);
  const b = new Uint8Array(hashB);
  let diff = 0;
  for (let i = 0; i < a.length; i++) diff |= a[i] ^ b[i];
  return diff === 0;
}

function getWibNow(): Date {
  return new Date(Date.now() + 7 * 60 * 60 * 1000);
}

function isWithinBusinessHours(startHHMM: string, endHHMM: string): boolean {
  const now = getWibNow();
  const mins = now.getUTCHours() * 60 + now.getUTCMinutes();
  const [sh, sm] = (startHHMM || "08:00").split(":").map(Number);
  const [eh, em] = (endHHMM || "20:00").split(":").map(Number);
  const start = sh * 60 + sm;
  const end = eh * 60 + em;
  return start <= end ? mins >= start && mins <= end : mins >= start || mins <= end;
}

function formatWib(raw: string): string {
  if (!raw) return "-";
  const iso = raw.includes("T") ? raw : raw.replace(" ", "T") + "Z";
  const dt = new Date(iso);
  if (Number.isNaN(dt.getTime())) return raw;
  const wib = new Date(dt.getTime() + 7 * 60 * 60 * 1000);
  const dd = String(wib.getUTCDate()).padStart(2, "0");
  const mm = String(wib.getUTCMonth() + 1).padStart(2, "0");
  const yyyy = wib.getUTCFullYear();
  const hh = String(wib.getUTCHours()).padStart(2, "0");
  const mi = String(wib.getUTCMinutes()).padStart(2, "0");
  return `${dd}/${mm}/${yyyy} ${hh}:${mi} WIB`;
}

function afterHoursNote(env: Env): string {
  return (
    `<i>Catatan: Saat ini di luar jam operasional tim ` +
    `(${escapeHtml(env.BUSINESS_HOURS_START)}–${escapeHtml(env.BUSINESS_HOURS_END)} WIB). ` +
    `Pesan Anda tetap tercatat rapi dan akan kami tindak lanjuti pada jam operasional berikutnya.</i>`
  );
}

function parseAdminIds(env: Env): number[] {
  return (env.ADMIN_IDS || "")
    .split(",")
    .map((s) => Number(s.trim()))
    .filter((n) => Number.isFinite(n) && n !== 0);
}

function mainMenuKb(): InlineKeyboardMarkup {
  return {
    inline_keyboard: [
      [{ text: "Mulai Konsultasi Gratis", callback_data: "intake:start" }],
      [
        { text: "Layanan Kami", callback_data: "menu:services" },
        { text: "Portofolio Proyek", callback_data: "menu:portfolio" },
      ],
      [
        { text: "Promo Aktif", callback_data: "menu:promo" },
        { text: "FAQ & Cara Kerja", callback_data: "menu:faq" },
      ],
      [{ text: "Bicara dengan Tim", callback_data: "menu:handoff" }],
    ],
  };
}

function submenuKb(includeConsult = true): InlineKeyboardMarkup {
  const rows: InlineButton[][] = [];
  if (includeConsult) {
    rows.push([{ text: "Mulai Konsultasi Gratis", callback_data: "intake:start" }]);
  }
  rows.push([{ text: "← Menu Utama", callback_data: "menu:main" }]);
  return { inline_keyboard: rows };
}

function quickActionKb(): InlineKeyboardMarkup {
  return {
    inline_keyboard: [
      [
        { text: "Mulai Konsultasi Gratis", callback_data: "intake:start" },
        { text: "Bicara dengan Tim", callback_data: "menu:handoff" },
      ],
      [{ text: "← Menu Utama", callback_data: "menu:main" }],
    ],
  };
}

function segmentKb(): InlineKeyboardMarkup {
  return {
    inline_keyboard: [
      [
        { text: "Pelaku Usaha / UMKM", callback_data: "intake:seg:umkm" },
        { text: "Instansi / Swasta", callback_data: "intake:seg:instansi" },
      ],
      [
        { text: "Mahasiswa / Riset", callback_data: "intake:seg:mahasiswa" },
        { text: "Komunitas / Umum", callback_data: "intake:seg:umum" },
      ],
      [{ text: "Batalkan", callback_data: "intake:cancel" }],
    ],
  };
}

function serviceKb(): InlineKeyboardMarkup {
  return {
    inline_keyboard: [
      [{ text: "Web App / Website / PWA", callback_data: "intake:svc:web" }],
      [{ text: "AI / Computer Vision / OCR", callback_data: "intake:svc:ai" }],
      [{ text: "Otomasi Sistem (WA/PDF/Docker)", callback_data: "intake:svc:auto" }],
      [{ text: "Diskusi Konsep Dulu", callback_data: "intake:svc:diskusi" }],
      [{ text: "Batalkan", callback_data: "intake:cancel" }],
    ],
  };
}

function cancelKb(): InlineKeyboardMarkup {
  return { inline_keyboard: [[{ text: "Batalkan", callback_data: "intake:cancel" }]] };
}

function contactKb(): InlineKeyboardMarkup {
  return {
    inline_keyboard: [
      [{ text: "Gunakan Akun Telegram Ini", callback_data: "intake:contact:telegram" }],
      [{ text: "Batalkan", callback_data: "intake:cancel" }],
    ],
  };
}

function adminActionKb(customerId: number, ticketCode?: string | null): InlineKeyboardMarkup {
  const token = ticketCode || "NONE";
  return {
    inline_keyboard: [
      [
        { text: "Tandai Ditangani", callback_data: `adm:review:${customerId}:${token}` },
        { text: "Tutup & Aktifkan Bot", callback_data: `adm:close:${customerId}:${token}` },
      ],
    ],
  };
}

// ------------------------------------------------------------------
// Message Builders
// ------------------------------------------------------------------

function buildStartText(env: Env, firstName?: string): string {
  const greeting = firstName ? `Halo, <b>${escapeHtml(firstName)}</b>!` : "Halo!";
  return (
    `${greeting} Selamat datang di <b>${escapeHtml(env.BRAND_NAME)} — Solusi Aplikasi Digital</b>.\n\n` +
    "Kami membantu pelaku usaha/UMKM, instansi pemerintah maupun swasta, " +
    "mahasiswa/riset, komunitas, hingga pengguna umum merancang solusi digital " +
    "melalui <b>Web App/PWA</b>, <b>AI &amp; Computer Vision (OCR)</b>, serta " +
    "<b>Otomasi Sistem</b>.\n\n" +
    "Silakan pilih menu di bawah ini, atau langsung tuliskan kebutuhan Anda.\n" +
    `Website resmi: ${escapeHtml(env.WEBSITE_URL)}\n\n` +
    "<i>Catatan privasi: Riwayat percakapan dicatat untuk membantu pelayanan &amp; " +
    "tindak lanjut. Ketik /hapusdata kapan saja untuk informasi penghapusan data.</i>"
  );
}

function buildServicesText(env: Env): string {
  return (
    `<b>Layanan ${escapeHtml(env.BRAND_NAME)} — Solusi Aplikasi Digital</b>\n\n` +
    "Terbuka untuk pelaku usaha, instansi, mahasiswa/riset, komunitas, dan umum:\n\n" +
    "<b>1. Web App, Website &amp; PWA</b>\n" +
    "Pengembangan aplikasi web responsif, portal informasi, sistem operasional, hingga Progressive Web App (PWA).\n\n" +
    "<b>2. AI &amp; Computer Vision (termasuk OCR)</b>\n" +
    "Integrasi AI, pengolahan citra, dan Optical Character Recognition (OCR) untuk ekstraksi dan analisis dokumen otomatis.\n\n" +
    "<b>3. Otomasi Sistem</b>\n" +
    "Integrasi notifikasi WhatsApp, laporan PDF otomatis, bot layanan, hingga deployment terstruktur menggunakan Docker.\n\n" +
    `Info lengkap: ${escapeHtml(env.WEBSITE_URL)}`
  );
}

function buildPortfolioText(highlight?: string): string {
  const intro =
    highlight === "hpp"
      ? "<b>Sorotan Proyek: HPP &amp; Pricing Smart</b>\n" +
        "Produk resmi Gendigital.id untuk membantu perhitungan HPP &amp; strategi harga.\n" +
        "https://github.com/Shdyt13/Aplikasi-Cek-HPP\n\n<b>Daftar lengkap portofolio kami:</b>\n\n"
      : "<b>Portofolio Proyek Terkurasi — Gendigital.id</b>\n\nBerikut beberapa karya &amp; produk yang telah kami bangun:\n\n";
  return (
    intro +
    "1. <b>HPP &amp; Pricing Smart</b> <i>(Produk resmi Gendigital.id)</i>\n   https://github.com/Shdyt13/Aplikasi-Cek-HPP\n\n" +
    "2. <b>Smart Inventory Management</b> <i>(Produk resmi Gendigital.id)</i>\n   https://github.com/Shdyt13/smart-inventory-manajement\n\n" +
    "3. <b>Sistem Monitoring Toko</b>\n   https://github.com/Shdyt13/Sistem-Monitoring-Toko\n\n" +
    "4. <b>Comparative OCR Analysis</b>\n   https://github.com/Shdyt13/comparative-ocr-analysis\n\n" +
    "5. <b>SIPADU (Sistem Pengaduan Masyarakat)</b>\n   https://github.com/Shdyt13/Sistem-Informasi-Pengaduan-Masyarakat-SIPADU-\n\n" +
    "6. <b>Benan Island Resort Booking</b> <i>(status: prototipe)</i>\n   https://github.com/Shdyt13/benan-resort-booking"
  );
}

function buildPromoText(): string {
  return (
    "<b>Promo Aktif — Konsultasi &amp; Diskusi Sistem Gratis</b>\n\n" +
    "Saat ini <b>Gendigital.id</b> membuka sesi <b>Konsultasi &amp; Diskusi Sistem Gratis</b> tanpa biaya awal.\n\n" +
    "Anda dapat mendiskusikan:\n" +
    "• Ide aplikasi web, AI/OCR, atau otomasi alur kerja.\n" +
    "• Kendala sistem yang sedang dihadapi.\n" +
    "• Pemetaan kebutuhan awal sebelum menentukan ruang lingkup pengembangan.\n\n" +
    "Tekan <b>Mulai Konsultasi Gratis</b> di bawah untuk mengisi ringkasan kebutuhan Anda."
  );
}

function buildFaqText(env: Env): string {
  return (
    "<b>FAQ &amp; Cara Kerja Gendigital.id</b>\n\n" +
    "<b>Bagaimana alur pengerjaannya?</b>\n" +
    "1. Diskusi kebutuhan &amp; pemetaan masalah (gratis).\n" +
    "2. Penyusunan konsep &amp; ruang lingkup yang disepakati.\n" +
    "3. Pengembangan bertahap dengan laporan progres berkala.\n" +
    "4. Uji coba, penyesuaian, dan serah terima sistem.\n\n" +
    "<b>Bagaimana estimasi biaya &amp; waktu?</b>\n" +
    "Menyesuaikan kompleksitas dan kebutuhan masing-masing proyek—silakan mulai konsultasi gratis agar kami dapat memetakan secara transparan.\n\n" +
    `<b>Jam operasional tim:</b> ${escapeHtml(env.BUSINESS_HOURS_START)}–${escapeHtml(env.BUSINESS_HOURS_END)} WIB.\n` +
    `<b>Kontak Telegram:</b> ${escapeHtml(env.CONTACT_TELEGRAM_URL)}`
  );
}

// ------------------------------------------------------------------
// Telegram API Client
// ------------------------------------------------------------------

async function tgApi(
  env: Env,
  method: string,
  payload: Record<string, unknown>
): Promise<{ ok: boolean; result?: Record<string, unknown>; description?: string }> {
  const res = await fetch(`https://api.telegram.org/bot${env.TELEGRAM_BOT_TOKEN}/${method}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  return (await res.json()) as {
    ok: boolean;
    result?: Record<string, unknown>;
    description?: string;
  };
}

async function sendText(
  env: Env,
  chatId: number,
  text: string,
  replyMarkup?: InlineKeyboardMarkup,
  showTyping = true
): Promise<number | null> {
  if (showTyping) {
    await tgApi(env, "sendChatAction", { chat_id: chatId, action: "typing" }).catch(() => {});
  }
  const chunks = splitChunks(text);
  let lastMsgId: number | null = null;
  for (let i = 0; i < chunks.length; i++) {
    const isLast = i === chunks.length - 1;
    const res = await tgApi(env, "sendMessage", {
      chat_id: chatId,
      text: chunks[i],
      parse_mode: "HTML",
      disable_web_page_preview: true,
      ...(isLast && replyMarkup ? { reply_markup: replyMarkup } : {}),
    });
    if (res.ok && res.result && typeof res.result.message_id === "number") {
      lastMsgId = res.result.message_id;
    }
  }
  return lastMsgId;
}

async function editOrSend(
  env: Env,
  chatId: number,
  messageId: number,
  text: string,
  replyMarkup?: InlineKeyboardMarkup
): Promise<void> {
  const chunks = splitChunks(text);
  const res = await tgApi(env, "editMessageText", {
    chat_id: chatId,
    message_id: messageId,
    text: chunks[0],
    parse_mode: "HTML",
    disable_web_page_preview: true,
    ...(chunks.length === 1 && replyMarkup ? { reply_markup: replyMarkup } : {}),
  });
  if (!res.ok) {
    if (res.description && res.description.toLowerCase().includes("message is not modified")) {
      return;
    }
    await sendText(env, chatId, text, replyMarkup, false);
    return;
  }
  for (let i = 1; i < chunks.length; i++) {
    await sendText(env, chatId, chunks[i], i === chunks.length - 1 ? replyMarkup : undefined, false);
  }
}

// ------------------------------------------------------------------
// D1 Repository Helpers
// ------------------------------------------------------------------

async function ensureRulesSeeded(env: Env): Promise<void> {
  const row = await env.DB.prepare("SELECT COUNT(*) AS cnt FROM auto_reply_rules").first<{
    cnt: number;
  }>();
  if (row && Number(row.cnt) > 0) return;

  for (const r of DEFAULT_SEED_RULES) {
    const ins = await env.DB.prepare(
      "INSERT OR IGNORE INTO auto_reply_rules (rule_name, category, response_text, priority, is_active) VALUES (?, ?, ?, ?, 1)"
    )
      .bind(r.rule_name, r.category, r.response_text, r.priority)
      .run();
    const ruleId = ins.meta.last_row_id;
    if (ruleId) {
      for (const kw of r.keywords) {
        await env.DB.prepare("INSERT OR IGNORE INTO keywords (rule_id, keyword) VALUES (?, ?)")
          .bind(ruleId, kw.toLowerCase())
          .run();
      }
    }
  }
}

async function upsertUser(env: Env, user: TgUser): Promise<number> {
  await env.DB.prepare(
    `INSERT INTO users (telegram_id, username, first_name, last_name)
     VALUES (?, ?, ?, ?)
     ON CONFLICT(telegram_id) DO UPDATE SET
       username = excluded.username,
       first_name = excluded.first_name,
       last_name = excluded.last_name,
       updated_at = datetime('now')`
  )
    .bind(user.id, user.username ?? null, user.first_name ?? null, user.last_name ?? null)
    .run();
  const row = await env.DB.prepare("SELECT id FROM users WHERE telegram_id = ?")
    .bind(user.id)
    .first<{ id: number }>();
  return Number(row?.id ?? 0);
}

async function logConversation(
  env: Env,
  user: TgUser,
  incoming: string,
  outgoing: string,
  status: string
): Promise<void> {
  const internalUserId = await upsertUser(env, user);
  await env.DB.prepare(
    "INSERT INTO conversations (user_id, incoming_message, outgoing_message, status) VALUES (?, ?, ?, ?)"
  )
    .bind(internalUserId, incoming, outgoing, status)
    .run();
}

async function getSession(env: Env, userId: number): Promise<UserSession> {
  await env.DB.prepare("INSERT OR IGNORE INTO user_sessions (user_id) VALUES (?)")
    .bind(userId)
    .run();
  const row = await env.DB.prepare("SELECT * FROM user_sessions WHERE user_id = ?")
    .bind(userId)
    .first<Record<string, unknown>>();
  let draft: Record<string, string> = {};
  try {
    draft = JSON.parse(String(row?.draft_payload || "{}"));
  } catch {
    draft = {};
  }
  return {
    user_id: userId,
    mode: String(row?.mode || "bot"),
    current_step: String(row?.current_step || "idle"),
    draft_payload: draft,
    entry_source: String(row?.entry_source || ""),
    last_fallback_at: row?.last_fallback_at ? String(row.last_fallback_at) : null,
  };
}

async function updateSession(
  env: Env,
  userId: number,
  patch: Partial<{
    mode: string;
    current_step: string;
    draft_payload: Record<string, string>;
    entry_source: string;
    last_fallback_at: string | null;
  }>
): Promise<UserSession> {
  const cur = await getSession(env, userId);
  const next: UserSession = {
    ...cur,
    ...patch,
    draft_payload: patch.draft_payload !== undefined ? patch.draft_payload : cur.draft_payload,
  };
  await env.DB.prepare(
    `UPDATE user_sessions
     SET mode = ?, current_step = ?, draft_payload = ?, entry_source = ?, last_fallback_at = ?, updated_at = datetime('now')
     WHERE user_id = ?`
  )
    .bind(
      next.mode,
      next.current_step,
      JSON.stringify(next.draft_payload),
      next.entry_source,
      next.last_fallback_at,
      userId
    )
    .run();
  return next;
}

async function isAdmin(env: Env, userId: number): Promise<boolean> {
  if (parseAdminIds(env).includes(userId)) return true;
  const row = await env.DB.prepare("SELECT 1 AS ok FROM admin_users WHERE telegram_id = ?")
    .bind(userId)
    .first();
  return row !== null;
}

async function getAdminNotifyTargets(env: Env, excludeUserId?: number): Promise<number[]> {
  const groupId = Number((env.ADMIN_NOTIFY_GROUP_ID || "").trim());
  if (Number.isFinite(groupId) && groupId !== 0) return [groupId];

  const ids = new Set<number>(parseAdminIds(env));
  const dbAdmins = await env.DB.prepare("SELECT telegram_id FROM admin_users").all<{
    telegram_id: number;
  }>();
  for (const r of dbAdmins.results) ids.add(Number(r.telegram_id));
  if (excludeUserId !== undefined) ids.delete(excludeUserId);
  return [...ids];
}

async function notifyAdmins(
  env: Env,
  customerId: number,
  text: string,
  ticketCode?: string | null,
  withButtons = true
): Promise<void> {
  const targets = await getAdminNotifyTargets(env, customerId);
  const kb = withButtons ? adminActionKb(customerId, ticketCode) : undefined;
  for (const targetChatId of targets) {
    const msgId = await sendText(env, targetChatId, text, kb, false);
    if (msgId) {
      await env.DB.prepare(
        `INSERT OR REPLACE INTO admin_message_bridge (admin_chat_id, admin_message_id, customer_user_id, ticket_code)
         VALUES (?, ?, ?, ?)`
      )
        .bind(targetChatId, msgId, customerId, ticketCode ?? null)
        .run();
    }
  }
}

async function listRules(env: Env, activeOnly = false): Promise<RuleRow[]> {
  await ensureRulesSeeded(env);
  const sql = activeOnly
    ? "SELECT * FROM auto_reply_rules WHERE is_active = 1 ORDER BY priority DESC, id ASC"
    : "SELECT * FROM auto_reply_rules ORDER BY priority DESC, id ASC";
  const rulesRes = await env.DB.prepare(sql).all<Omit<RuleRow, "keywords">>();
  const kwRes = await env.DB.prepare("SELECT rule_id, keyword FROM keywords ORDER BY id ASC").all<{
    rule_id: number;
    keyword: string;
  }>();
  const kwMap = new Map<number, string[]>();
  for (const k of kwRes.results) {
    const arr = kwMap.get(k.rule_id) ?? [];
    arr.push(k.keyword);
    kwMap.set(k.rule_id, arr);
  }
  return rulesRes.results.map((r) => ({ ...r, keywords: kwMap.get(r.id) ?? [] }));
}

function matchRule(rules: RuleRow[], text: string): { rule: RuleRow; keyword: string } | null {
  const norm = text.trim().toLowerCase().replace(/\s+/g, " ");
  if (!norm) return null;
  let best: { rule: RuleRow; keyword: string } | null = null;
  for (const rule of rules) {
    if (!rule.is_active) continue;
    for (const kw of rule.keywords) {
      const cleanKw = kw.trim().toLowerCase().replace(/\s+/g, " ");
      if (!cleanKw) continue;
      const escaped = cleanKw.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
      const re = new RegExp(`(?<!\\w)${escaped}(?!\\w)`, "i");
      if (re.test(norm)) {
        if (
          !best ||
          rule.priority > best.rule.priority ||
          (rule.priority === best.rule.priority && cleanKw.length > best.keyword.length)
        ) {
          best = { rule, keyword: cleanKw };
        }
      }
    }
  }
  return best;
}

async function createTicket(
  env: Env,
  user: TgUser,
  segment: string,
  serviceType: string,
  brief: string,
  contactInfo: string
): Promise<TicketRow> {
  const year = getWibNow().getUTCFullYear();
  const prefix = `GD-${year}-`;
  const cntRow = await env.DB.prepare(
    "SELECT COUNT(*) AS cnt FROM consultation_tickets WHERE ticket_code LIKE ?"
  )
    .bind(`${prefix}%`)
    .first<{ cnt: number }>();
  let seq = Number(cntRow?.cnt ?? 0) + 1;
  let ticketCode = `${prefix}${String(seq).padStart(4, "0")}`;
  while (
    await env.DB.prepare("SELECT 1 FROM consultation_tickets WHERE ticket_code = ?")
      .bind(ticketCode)
      .first()
  ) {
    seq++;
    ticketCode = `${prefix}${String(seq).padStart(4, "0")}`;
  }
  const fullName = [user.first_name, user.last_name].filter(Boolean).join(" ").trim() || "Pengguna";
  await env.DB.prepare(
    `INSERT INTO consultation_tickets
     (ticket_code, user_id, username, full_name, segment, service_type, brief, contact_info, status)
     VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'new')`
  )
    .bind(ticketCode, user.id, user.username ?? null, fullName, segment, serviceType, brief, contactInfo)
    .run();
  const ticket = await env.DB.prepare("SELECT * FROM consultation_tickets WHERE ticket_code = ?")
    .bind(ticketCode)
    .first<TicketRow>();
  return ticket!;
}

async function finalizeTicket(
  env: Env,
  user: TgUser,
  chatId: number,
  contactInfo: string,
  editMessageId?: number
): Promise<void> {
  const session = await getSession(env, user.id);
  const ticket = await createTicket(
    env,
    user,
    session.draft_payload.segment || "Komunitas / Umum",
    session.draft_payload.service_type || "Diskusi Konsep Dulu",
    session.draft_payload.brief || "-",
    contactInfo
  );
  await updateSession(env, user.id, { current_step: "idle", draft_payload: {} });

  const open = isWithinBusinessHours(env.BUSINESS_HOURS_START, env.BUSINESS_HOURS_END);
  let confirm =
    "<b>Permintaan Konsultasi Berhasil Dicatat</b>\n\n" +
    `• <b>Kode Tiket:</b> <code>${escapeHtml(ticket.ticket_code)}</code>\n` +
    `• <b>Kalangan:</b> ${escapeHtml(ticket.segment)}\n` +
    `• <b>Kebutuhan:</b> ${escapeHtml(ticket.service_type)}\n` +
    `• <b>Ringkasan:</b> ${escapeHtml(ticket.brief)}\n` +
    `• <b>Kontak:</b> ${escapeHtml(ticket.contact_info)}\n\n` +
    "Terima kasih! Tim <b>Gendigital.id</b> akan segera meninjau permintaan Anda dan menghubungi Anda kembali.";
  if (!open) confirm += `\n\n${afterHoursNote(env)}`;
  confirm += "\n\n<i>Gunakan /menu kapan saja untuk melihat informasi lainnya.</i>";

  await logConversation(env, user, `[Tiket ${ticket.ticket_code}] ${ticket.brief}`, confirm, "ticket_created");

  if (editMessageId) {
    await editOrSend(env, chatId, editMessageId, confirm, submenuKb(false));
  } else {
    await sendText(env, chatId, confirm, submenuKb(false));
  }

  const sender = ticket.username
    ? `${escapeHtml(ticket.full_name)} (@${escapeHtml(ticket.username)})`
    : escapeHtml(ticket.full_name || "Pengguna");
  const adminCard =
    "<b>Tiket Konsultasi Baru</b>\n\n" +
    `• <b>Kode:</b> <code>${escapeHtml(ticket.ticket_code)}</code>\n` +
    `• <b>Pengirim:</b> ${sender}\n` +
    `• <b>User ID:</b> <code>${ticket.user_id}</code>\n` +
    `• <b>Kalangan:</b> ${escapeHtml(ticket.segment)}\n` +
    `• <b>Layanan:</b> ${escapeHtml(ticket.service_type)}\n` +
    `• <b>Kontak:</b> ${escapeHtml(ticket.contact_info)}\n` +
    `• <b>Waktu:</b> ${escapeHtml(formatWib(ticket.created_at))}\n\n` +
    `<b>Ringkasan Kebutuhan:</b>\n${escapeHtml(ticket.brief)}\n\n` +
    "<i>Balas (Reply) pesan ini langsung di Telegram untuk membalas pelanggan.</i>";

  await notifyAdmins(env, user.id, adminCard, ticket.ticket_code, true);
}

// ------------------------------------------------------------------
// Update Routers (Commands, Callbacks, Messages)
// ------------------------------------------------------------------

async function handleCallback(env: Env, cb: TgCallbackQuery): Promise<void> {
  await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id }).catch(() => {});
  const data = (cb.data || "").trim();
  const user = cb.from;
  const chatId = cb.message?.chat.id ?? user.id;
  const msgId = cb.message?.message_id ?? 0;

  if (data === "menu:main") {
    await updateSession(env, user.id, { mode: "bot", current_step: "idle", draft_payload: {} });
    await editOrSend(env, chatId, msgId, buildStartText(env, user.first_name), mainMenuKb());
    return;
  }
  if (data === "menu:services") {
    await editOrSend(env, chatId, msgId, buildServicesText(env), submenuKb(true));
    return;
  }
  if (data === "menu:portfolio") {
    await editOrSend(env, chatId, msgId, buildPortfolioText(), submenuKb(true));
    return;
  }
  if (data === "menu:promo") {
    await editOrSend(env, chatId, msgId, buildPromoText(), submenuKb(true));
    return;
  }
  if (data === "menu:faq") {
    await editOrSend(env, chatId, msgId, buildFaqText(env), submenuKb(true));
    return;
  }
  if (data === "menu:handoff") {
    await updateSession(env, user.id, { mode: "human_active", current_step: "idle", draft_payload: {} });
    const open = isWithinBusinessHours(env.BUSINESS_HOURS_START, env.BUSINESS_HOURS_END);
    let text =
      "<b>Terhubung dengan Tim Gendigital.id</b>\n\n" +
      "Mode balasan otomatis saya jeda sementara agar Anda dapat berdiskusi langsung dengan tim kami di chat ini.\n\n" +
      `Silakan tuliskan pesan atau kirimkan lampiran Anda di sini. Anda juga bisa menghubungi ${escapeHtml(env.CONTACT_TELEGRAM_URL)}.`;
    if (!open) text += `\n\n${afterHoursNote(env)}`;
    text += "\n\n<i>Ketik /menu kapan saja jika ingin membuka kembali menu otomatis.</i>";
    await editOrSend(env, chatId, msgId, text, submenuKb(false));

    const sender = user.username
      ? `${escapeHtml(user.first_name || "Pengguna")} (@${escapeHtml(user.username)})`
      : escapeHtml(user.first_name || "Pengguna");
    await notifyAdmins(
      env,
      user.id,
      "<b>Permintaan Bicara dengan Tim</b>\n\n" +
        `• <b>Pengirim:</b> ${sender}\n` +
        `• <b>User ID:</b> <code>${user.id}</code>\n` +
        "• <b>Mode Sesi:</b> <code>human_active</code> (auto-reply dijeda)\n\n" +
        "<i>Balas (Reply) pesan ini untuk langsung membalas pelanggan.</i>",
      null,
      true
    );
    return;
  }

  if (data === "intake:start") {
    await updateSession(env, user.id, { mode: "bot", current_step: "ask_segment", draft_payload: {} });
    await editOrSend(
      env,
      chatId,
      msgId,
      "<b>Langkah 1 dari 4 — Pilih Kalangan Anda</b>\n\nAgar diskusi lebih tepat sasaran, kebutuhan Anda berasal dari kalangan mana?",
      segmentKb()
    );
    return;
  }
  if (data.startsWith("intake:seg:")) {
    const seg = SEGMENT_LABELS[data.slice("intake:seg:".length)] || "Komunitas / Umum";
    const cur = await getSession(env, user.id);
    await updateSession(env, user.id, {
      current_step: "ask_service",
      draft_payload: { ...cur.draft_payload, segment: seg },
    });
    await editOrSend(
      env,
      chatId,
      msgId,
      `<b>Langkah 2 dari 4 — Pilih Kebutuhan Utama</b>\n\nKalangan dipilih: <b>${escapeHtml(seg)}</b>\n\nSolusi apa yang sedang Anda rencanakan atau butuhkan?`,
      serviceKb()
    );
    return;
  }
  if (data.startsWith("intake:svc:")) {
    const svc = SERVICE_LABELS[data.slice("intake:svc:".length)] || "Diskusi Konsep Dulu";
    const cur = await getSession(env, user.id);
    await updateSession(env, user.id, {
      current_step: "ask_brief",
      draft_payload: { ...cur.draft_payload, service_type: svc },
    });
    await editOrSend(
      env,
      chatId,
      msgId,
      `<b>Langkah 3 dari 4 — Ceritakan Ringkasan Kebutuhan</b>\n\nKebutuhan dipilih: <b>${escapeHtml(svc)}</b>\n\nSilakan tuliskan ringkasan ide, tujuan, atau kendala sistem Anda dalam <b>satu pesan teks</b> di chat ini.`,
      cancelKb()
    );
    return;
  }
  if (data === "intake:contact:telegram") {
    const contact = user.username ? `Telegram (@${user.username})` : "Akun Telegram ini";
    await finalizeTicket(env, user, chatId, contact, msgId);
    return;
  }
  if (data === "intake:cancel") {
    await updateSession(env, user.id, { current_step: "idle", draft_payload: {} });
    await editOrSend(
      env,
      chatId,
      msgId,
      "Pengisian formulir konsultasi dibatalkan.\n\nSilakan pilih menu di bawah ini jika ada hal lain yang ingin Anda lihat.",
      mainMenuKb()
    );
    return;
  }

  if (data.startsWith("adm:")) {
    if (!(await isAdmin(env, user.id))) {
      await tgApi(env, "answerCallbackQuery", {
        callback_query_id: cb.id,
        text: "Akses ditolak. Khusus administrator.",
        show_alert: true,
      });
      return;
    }
    const [, action, custStr, token] = data.split(":");
    const customerId = Number(custStr);
    const ticketCode = token && token !== "NONE" ? token : null;
    if (!Number.isFinite(customerId)) return;

    const baseText = escapeHtml(cb.message?.text || "Notifikasi Admin");
    if (action === "review") {
      await updateSession(env, customerId, { mode: "human_active" });
      if (ticketCode) {
        await env.DB.prepare(
          "UPDATE consultation_tickets SET status = 'in_review', updated_at = datetime('now') WHERE ticket_code = ?"
        )
          .bind(ticketCode)
          .run();
      }
      await editOrSend(
        env,
        chatId,
        msgId,
        `${baseText}\n\n<i>Status diperbarui: Ditangani tim (human_active${ticketCode ? `, tiket ${escapeHtml(ticketCode)}: in_review` : ""}).</i>`,
        adminActionKb(customerId, ticketCode)
      );
      return;
    }
    if (action === "close") {
      await updateSession(env, customerId, { mode: "bot" });
      if (ticketCode) {
        await env.DB.prepare(
          "UPDATE consultation_tickets SET status = 'closed', updated_at = datetime('now') WHERE ticket_code = ?"
        )
          .bind(ticketCode)
          .run();
      }
      await editOrSend(
        env,
        chatId,
        msgId,
        `${baseText}\n\n<i>Sesi ditutup &amp; auto-reply bot diaktifkan kembali.</i>`
      );
    }
  }
}

async function handleCommand(env: Env, msg: TgMessage, cmd: string, rawArgs: string): Promise<boolean> {
  const user = msg.from;
  if (!user) return false;
  const chatId = msg.chat.id;
  const args = rawArgs ? rawArgs.split(/\s+/).filter(Boolean) : [];

  if (cmd === "/start") {
    const payload = (args[0] || "").toLowerCase();
    let text = buildStartText(env, user.first_name);
    let kb: InlineKeyboardMarkup = mainMenuKb();
    let step = "idle";
    if (payload === "konsultasi" || payload === "consult") {
      text =
        "<b>Langkah 1 dari 4 — Mulai Konsultasi Gratis</b>\n\n" +
        "Selamat datang di <b>Gendigital.id</b>! Agar diskusi lebih tepat sasaran, kebutuhan Anda berasal dari kalangan mana?";
      kb = segmentKb();
      step = "ask_segment";
    } else if (payload === "promo_konsultasi") {
      text = buildPromoText();
      kb = submenuKb(true);
    } else if (payload === "proj_hpp") {
      text = buildPortfolioText("hpp");
      kb = submenuKb(true);
    } else if (payload === "layanan") {
      text = buildServicesText(env);
      kb = submenuKb(true);
    }
    await updateSession(env, user.id, {
      mode: "bot",
      current_step: step,
      draft_payload: {},
      entry_source: payload || "direct",
    });
    await logConversation(env, user, `/start ${payload}`.trim(), text, "command_start");
    await sendText(env, chatId, text, kb);
    return true;
  }

  if (cmd === "/menu") {
    await updateSession(env, user.id, { mode: "bot", current_step: "idle", draft_payload: {} });
    await sendText(env, chatId, buildStartText(env, user.first_name), mainMenuKb());
    return true;
  }

  if (cmd === "/batal") {
    const session = await getSession(env, user.id);
    const wasActive = session.current_step !== "idle";
    await updateSession(env, user.id, { current_step: "idle", draft_payload: {} });
    await sendText(
      env,
      chatId,
      wasActive
        ? "Pengisian formulir konsultasi dibatalkan.\n\nAnda dapat memulai kembali kapan saja melalui menu di bawah."
        : "Tidak ada formulir yang sedang berlangsung.\n\nGunakan menu di bawah ini jika ada yang bisa kami bantu.",
      mainMenuKb()
    );
    return true;
  }

  if (cmd === "/help") {
    const text =
      `<b>Panduan Penggunaan Bot ${escapeHtml(env.BRAND_NAME)}</b>\n\n` +
      "<b>Perintah yang tersedia:</b>\n" +
      "• /start — Mulai interaksi &amp; buka menu utama\n" +
      "• /menu — Tampilkan menu interaktif layanan\n" +
      "• /batal — Batalkan pengisian formulir konsultasi\n" +
      "• /help — Tampilkan panduan ini\n" +
      "• /status — Periksa status operasional bot\n" +
      "• /about — Informasi tentang layanan &amp; bot\n" +
      "• /hapusdata — Informasi permintaan penghapusan data\n\n" +
      `<b>Jam operasional tim:</b> ${escapeHtml(env.BUSINESS_HOURS_START)}–${escapeHtml(env.BUSINESS_HOURS_END)} WIB.`;
    await sendText(env, chatId, text, mainMenuKb());
    return true;
  }

  if (cmd === "/status") {
    const rules = await listRules(env, true);
    const aiLabel = env.AI_ENABLED === "true" && env.AI_API_KEY ? "Aktif" : "Nonaktif";
    await sendText(
      env,
      chatId,
      `<b>Status Bot ${escapeHtml(env.BRAND_NAME)}</b>\n\n` +
        "• <b>Status Bot:</b> Online (Cloudflare Workers 24/7)\n" +
        `• <b>Versi:</b> ${APP_VERSION}\n` +
        `• <b>Aturan Aktif:</b> ${rules.length}\n` +
        `• <b>Integrasi AI:</b> ${aiLabel}\n` +
        `• <b>Jam Operasional:</b> ${escapeHtml(env.BUSINESS_HOURS_START)}–${escapeHtml(env.BUSINESS_HOURS_END)} WIB`
    );
    return true;
  }

  if (cmd === "/about") {
    await sendText(
      env,
      chatId,
      `<b>Telegram Auto Reply Bot — ${escapeHtml(env.BRAND_NAME)} v${APP_VERSION}</b>\n\n` +
        "Asisten layanan pelanggan otomatis berbasis Cloudflare Workers &amp; D1 untuk <b>Gendigital.id — Solusi Aplikasi Digital</b>.\n\n" +
        `• Website: ${escapeHtml(env.WEBSITE_URL)}\n` +
        `• Kontak Telegram: ${escapeHtml(env.CONTACT_TELEGRAM_URL)}`
    );
    return true;
  }

  if (cmd === "/hapusdata") {
    await sendText(
      env,
      chatId,
      "<b>Permintaan Penghapusan Data</b>\n\n" +
        "Permintaan penghapusan riwayat percakapan atau data tiket Anda baru saja kami teruskan ke admin untuk ditindaklanjuti.\n\n" +
        `Anda juga dapat menghubungi ${escapeHtml(env.CONTACT_TELEGRAM_URL)}.`,
      submenuKb(false)
    );
    const sender = user.username
      ? `${escapeHtml(user.first_name || "Pengguna")} (@${escapeHtml(user.username)})`
      : escapeHtml(user.first_name || "Pengguna");
    await notifyAdmins(
      env,
      user.id,
      `<b>Permintaan Penghapusan Data (/hapusdata)</b>\n\n• <b>Pengirim:</b> ${sender}\n• <b>User ID:</b> <code>${user.id}</code>`,
      null,
      false
    );
    return true;
  }

  // --- Admin Commands ---
  const adminCmds = new Set([
    "/admin", "/stats", "/inbox", "/leads", "/reply", "/pause",
    "/resume", "/rules", "/addrule", "/togglerule", "/delrule", "/errors",
  ]);
  if (!adminCmds.has(cmd)) return false;

  if (!(await isAdmin(env, user.id))) {
    await sendText(env, chatId, ACCESS_DENIED);
    return true;
  }

  if (cmd === "/admin") {
    await sendText(
      env,
      chatId,
      "<b>Panel Admin Gendigital.id</b>\n\n" +
        "<b>Pelayanan &amp; Tiket:</b>\n" +
        "• /leads [status|jumlah] — Daftar tiket konsultasi\n" +
        "• /inbox [jumlah] — Pesan masuk terbaru &amp; mode sesi\n" +
        "• /reply &lt;user_id|ticket_code&gt; &lt;pesan&gt; — Balas pelanggan manual\n" +
        "• /pause &lt;user_id&gt; / /resume &lt;user_id&gt; — Jeda/aktifkan bot\n\n" +
        "<b>Aturan &amp; Statistik:</b>\n" +
        "• /stats, /rules, /addrule, /togglerule, /delrule, /errors"
    );
    return true;
  }

  if (cmd === "/stats") {
    const [uCnt, cCnt, tCnt, tNew, allRules] = await Promise.all([
      env.DB.prepare("SELECT COUNT(*) AS c FROM users").first<{ c: number }>(),
      env.DB.prepare("SELECT COUNT(*) AS c FROM conversations").first<{ c: number }>(),
      env.DB.prepare("SELECT COUNT(*) AS c FROM consultation_tickets").first<{ c: number }>(),
      env.DB.prepare("SELECT COUNT(*) AS c FROM consultation_tickets WHERE status = 'new'").first<{ c: number }>(),
      listRules(env, false),
    ]);
    const activeCount = allRules.filter((r) => r.is_active).length;
    await sendText(
      env,
      chatId,
      "<b>Statistik Penggunaan Bot</b>\n\n" +
        `• <b>Total Pengguna:</b> ${uCnt?.c ?? 0}\n` +
        `• <b>Total Percakapan Tercatat:</b> ${cCnt?.c ?? 0}\n` +
        `• <b>Tiket Konsultasi:</b> ${tCnt?.c ?? 0} total (${tNew?.c ?? 0} baru)\n` +
        `• <b>Aturan Balasan:</b> ${activeCount} aktif / ${allRules.length} total`
    );
    return true;
  }

  if (cmd === "/inbox") {
    const limit = Math.max(1, Math.min(20, Number(args[0]) || 5));
    const res = await env.DB.prepare(
      `SELECT c.incoming_message, c.status, c.created_at, u.telegram_id, u.username, u.first_name,
              COALESCE(s.mode, 'bot') AS session_mode
       FROM conversations c
       JOIN users u ON u.id = c.user_id
       LEFT JOIN user_sessions s ON s.user_id = u.telegram_id
       ORDER BY c.id DESC LIMIT ?`
    )
      .bind(limit)
      .all<Record<string, unknown>>();
    if (!res.results.length) {
      await sendText(env, chatId, "Belum ada pesan masuk yang tercatat.");
      return true;
    }
    const blocks = [`<b>Inbox — ${res.results.length} Pesan Terbaru</b>`];
    for (const r of res.results) {
      const sender = r.username
        ? `${escapeHtml(r.first_name || "Pengguna")} (@${escapeHtml(r.username)})`
        : escapeHtml(r.first_name || "Pengguna");
      blocks.push(
        "──────────────\n" +
          `<b>${sender}</b> | ID: <code>${r.telegram_id}</code>\n` +
          `Waktu: ${escapeHtml(formatWib(String(r.created_at)))} | Mode: <code>${escapeHtml(r.session_mode)}</code>\n` +
          `Pesan: ${escapeHtml(String(r.incoming_message).slice(0, 140))}\n` +
          `Status: <code>${escapeHtml(r.status)}</code>`
      );
    }
    await sendText(env, chatId, blocks.join("\n\n"));
    return true;
  }

  if (cmd === "/leads") {
    const valid = new Set(["new", "in_review", "replied", "closed"]);
    const first = (args[0] || "").toLowerCase();
    const statusFilter = valid.has(first) ? first : null;
    const limit = !statusFilter && args[0] ? Math.max(1, Math.min(20, Number(args[0]) || 10)) : 10;
    const res = statusFilter
      ? await env.DB.prepare("SELECT * FROM consultation_tickets WHERE status = ? ORDER BY id DESC LIMIT ?")
          .bind(statusFilter, limit)
          .all<TicketRow>()
      : await env.DB.prepare("SELECT * FROM consultation_tickets ORDER BY id DESC LIMIT ?")
          .bind(limit)
          .all<TicketRow>();
    if (!res.results.length) {
      await sendText(env, chatId, "Belum ada tiket konsultasi yang sesuai.");
      return true;
    }
    const blocks = [`<b>Daftar ${res.results.length} Tiket Konsultasi</b>`];
    for (const t of res.results) {
      const sender = t.username
        ? `${escapeHtml(t.full_name)} (@${escapeHtml(t.username)})`
        : escapeHtml(t.full_name || "Pengguna");
      blocks.push(
        "──────────────\n" +
          `<code>${escapeHtml(t.ticket_code)}</code> [<b>${escapeHtml(t.status)}</b>]\n` +
          `Pengirim: ${sender} (ID: <code>${t.user_id}</code>)\n` +
          `Kalangan: ${escapeHtml(t.segment)} | Layanan: ${escapeHtml(t.service_type)}\n` +
          `Kontak: ${escapeHtml(t.contact_info)} | ${escapeHtml(formatWib(t.created_at))}\n` +
          `Brief: ${escapeHtml(t.brief.slice(0, 160))}`
      );
    }
    await sendText(env, chatId, blocks.join("\n\n"));
    return true;
  }

  if (cmd === "/reply") {
    if (args.length < 2) {
      await sendText(env, chatId, "Format: <code>/reply &lt;user_id|ticket_code&gt; &lt;pesan&gt;</code>");
      return true;
    }
    const target = args[0];
    const body = rawArgs.slice(target.length).trim();
    let customerId = 0;
    let ticketCode: string | null = null;
    if (target.toUpperCase().startsWith("GD-")) {
      const t = await env.DB.prepare(
        "SELECT * FROM consultation_tickets WHERE UPPER(ticket_code) = UPPER(?)"
      )
        .bind(target)
        .first<TicketRow>();
      if (!t) {
        await sendText(env, chatId, `Tiket <code>${escapeHtml(target)}</code> tidak ditemukan.`);
        return true;
      }
      customerId = t.user_id;
      ticketCode = t.ticket_code;
    } else {
      customerId = Number(target);
      if (!Number.isFinite(customerId) || customerId === 0) {
        await sendText(env, chatId, "Target harus berupa angka User ID atau kode tiket GD-YYYY-XXXX.");
        return true;
      }
    }
    await sendText(env, customerId, `<b>Balasan dari Tim Gendigital.id:</b>\n\n${escapeHtml(body)}`);
    await updateSession(env, customerId, { mode: "human_active" });
    if (ticketCode) {
      await env.DB.prepare(
        "UPDATE consultation_tickets SET status = 'replied', updated_at = datetime('now') WHERE ticket_code = ?"
      )
        .bind(ticketCode)
        .run();
    }
    await sendText(env, chatId, `Balasan terkirim ke <code>${customerId}</code> (mode: human_active).`);
    return true;
  }

  if (cmd === "/pause" || cmd === "/resume") {
    const targetId = Number(args[0]);
    if (!Number.isFinite(targetId) || targetId === 0) {
      await sendText(env, chatId, `Format: <code>${cmd} user_id</code>`);
      return true;
    }
    const mode = cmd === "/pause" ? "human_active" : "bot";
    await updateSession(env, targetId, { mode });
    await sendText(env, chatId, `Mode sesi user <code>${targetId}</code> diubah ke <b>${mode}</b>.`);
    return true;
  }

  if (cmd === "/rules") {
    const rules = await listRules(env, false);
    const lines = ["<b>Daftar Aturan Balasan:</b>"];
    for (const r of rules) {
      lines.push(
        `• <b>${escapeHtml(r.rule_name)}</b> [${r.is_active ? "ON" : "OFF"}] (prio=${r.priority}): <code>${escapeHtml(r.keywords.slice(0, 4).join(", "))}</code>`
      );
    }
    await sendText(env, chatId, lines.join("\n"));
    return true;
  }

  if (cmd === "/addrule") {
    const parts = rawArgs.split("|").map((p) => p.trim());
    if (parts.length < 4 || parts.slice(0, 4).some((p) => !p)) {
      await sendText(env, chatId, "Format: <code>/addrule nama|prioritas|kw1,kw2|balasan</code>");
      return true;
    }
    const [ruleName, prioStr, kwStr, ...rest] = parts;
    const prio = Number(prioStr);
    if (!Number.isFinite(prio)) {
      await sendText(env, chatId, "Prioritas harus angka.");
      return true;
    }
    const res = await env.DB.prepare(
      "INSERT OR IGNORE INTO auto_reply_rules (rule_name, category, response_text, priority, is_active) VALUES (?, 'custom', ?, ?, 1)"
    )
      .bind(ruleName, rest.join("|"), prio)
      .run();
    const ruleId = res.meta.last_row_id;
    if (ruleId) {
      for (const kw of kwStr.split(",").map((k) => k.trim().toLowerCase()).filter(Boolean)) {
        await env.DB.prepare("INSERT OR IGNORE INTO keywords (rule_id, keyword) VALUES (?, ?)")
          .bind(ruleId, kw)
          .run();
      }
      await sendText(env, chatId, `Aturan <b>${escapeHtml(ruleName)}</b> berhasil ditambahkan.`);
    } else {
      await sendText(env, chatId, `Aturan <b>${escapeHtml(ruleName)}</b> sudah ada.`);
    }
    return true;
  }

  if (cmd === "/togglerule") {
    if (args.length !== 2 || !["on", "off"].includes(args[1].toLowerCase())) {
      await sendText(env, chatId, "Format: <code>/togglerule nama on|off</code>");
      return true;
    }
    const active = args[1].toLowerCase() === "on" ? 1 : 0;
    const res = await env.DB.prepare("UPDATE auto_reply_rules SET is_active = ? WHERE rule_name = ?")
      .bind(active, args[0])
      .run();
    await sendText(
      env,
      chatId,
      (res.meta.changes ?? 0) > 0
        ? `Aturan <b>${escapeHtml(args[0])}</b> berhasil ${active ? "diaktifkan" : "dinonaktifkan"}.`
        : `Aturan <b>${escapeHtml(args[0])}</b> tidak ditemukan.`
    );
    return true;
  }

  if (cmd === "/delrule") {
    if (args.length !== 1) {
      await sendText(env, chatId, "Format: <code>/delrule nama</code>");
      return true;
    }
    const res = await env.DB.prepare("DELETE FROM auto_reply_rules WHERE rule_name = ?")
      .bind(args[0])
      .run();
    await sendText(
      env,
      chatId,
      (res.meta.changes ?? 0) > 0
        ? `Aturan <b>${escapeHtml(args[0])}</b> berhasil dihapus.`
        : `Aturan <b>${escapeHtml(args[0])}</b> tidak ditemukan.`
    );
    return true;
  }

  if (cmd === "/errors") {
    await sendText(
      env,
      chatId,
      "Pemantauan error aktif melalui <b>Cloudflare Workers Observability</b> (Logs &amp; Traces)."
    );
    return true;
  }

  return true;
}

async function handleMessage(env: Env, msg: TgMessage): Promise<void> {
  const user = msg.from;
  if (!user) return;
  const chatId = msg.chat.id;
  const text = (msg.text || "").trim();

  // 1. Slash commands
  if (text.startsWith("/")) {
    const spaceIdx = text.indexOf(" ");
    const rawCmd = (spaceIdx === -1 ? text : text.slice(0, spaceIdx)).split("@")[0].toLowerCase();
    const rawArgs = spaceIdx === -1 ? "" : text.slice(spaceIdx + 1).trim();
    if (await handleCommand(env, msg, rawCmd, rawArgs)) return;
  }

  // 2. Admin Reply Bridge (strictly verified admin)
  if (msg.reply_to_message && (await isAdmin(env, user.id))) {
    const bridge = await env.DB.prepare(
      "SELECT customer_user_id, ticket_code FROM admin_message_bridge WHERE admin_chat_id = ? AND admin_message_id = ?"
    )
      .bind(chatId, msg.reply_to_message.message_id)
      .first<{ customer_user_id: number; ticket_code: string | null }>();
    if (bridge) {
      if (text) {
        await sendText(
          env,
          bridge.customer_user_id,
          `<b>Balasan dari Tim Gendigital.id:</b>\n\n${escapeHtml(text)}`
        );
      } else {
        await tgApi(env, "copyMessage", {
          chat_id: bridge.customer_user_id,
          from_chat_id: chatId,
          message_id: msg.message_id,
        });
      }
      await updateSession(env, bridge.customer_user_id, { mode: "human_active" });
      if (bridge.ticket_code) {
        await env.DB.prepare(
          "UPDATE consultation_tickets SET status = 'replied', updated_at = datetime('now') WHERE ticket_code = ?"
        )
          .bind(bridge.ticket_code)
          .run();
      }
      await sendText(
        env,
        chatId,
        `Balasan diteruskan ke pelanggan${bridge.ticket_code ? ` (tiket <code>${escapeHtml(bridge.ticket_code)}</code> → <b>replied</b>)` : ""}.\n<i>Mode sesi pelanggan: human_active.</i>`,
        undefined,
        false
      );
      return;
    }
  }

  // 3. Non-text attachments
  if (!text) {
    const kind = msg.photo
      ? "foto"
      : msg.document
        ? `dokumen${msg.document.file_name ? ` (${msg.document.file_name})` : ""}`
        : msg.voice
          ? "pesan suara"
          : msg.video
            ? "video"
            : msg.sticker
              ? "stiker"
              : "lampiran";
    const session = await getSession(env, user.id);
    const open = isWithinBusinessHours(env.BUSINESS_HOURS_START, env.BUSINESS_HOURS_END);
    let ack =
      session.mode === "human_active"
        ? `Terima kasih, lampiran (${escapeHtml(kind)}) Anda sudah kami terima dan diteruskan ke tim Gendigital.id.`
        : `Terima kasih, lampiran (${escapeHtml(kind)}) Anda sudah kami terima dan dicatat untuk tim Gendigital.id.\n\nJika ada keterangan tambahan, silakan tuliskan dalam pesan teks atau gunakan /menu.`;
    if (!open) ack += `\n\n${afterHoursNote(env)}`;

    const incomingLog = msg.caption ? `[${kind}] ${msg.caption}` : `[${kind}]`;
    await logConversation(env, user, incomingLog, ack, "attachment_received");
    await sendText(env, chatId, ack, session.mode === "human_active" ? undefined : quickActionKb());

    if (env.NOTIFY_ADMIN_ON_MESSAGE === "true") {
      for (const target of await getAdminNotifyTargets(env, user.id)) {
        await tgApi(env, "copyMessage", {
          chat_id: target,
          from_chat_id: chatId,
          message_id: msg.message_id,
        }).catch(() => {});
      }
      const sender = user.username
        ? `${escapeHtml(user.first_name || "Pengguna")} (@${escapeHtml(user.username)})`
        : escapeHtml(user.first_name || "Pengguna");
      await notifyAdmins(
        env,
        user.id,
        `<b>Lampiran Masuk Baru</b>\n\n• <b>Pengirim:</b> ${sender}\n• <b>User ID:</b> <code>${user.id}</code>\n• <b>Jenis:</b> ${escapeHtml(incomingLog)}\n\n<i>Balas (Reply) pesan ini untuk membalas pelanggan.</i>`,
        null,
        true
      );
    }
    return;
  }

  // 4. Active guided intake steps
  const session = await getSession(env, user.id);
  if (session.current_step === "ask_brief") {
    if (text.length < 5) {
      await sendText(
        env,
        chatId,
        "Mohon tuliskan ringkasan kebutuhan atau kendala Anda minimal beberapa kata agar tim kami dapat memahami konteksnya dengan baik.",
        cancelKb()
      );
      return;
    }
    await updateSession(env, user.id, {
      current_step: "ask_contact",
      draft_payload: { ...session.draft_payload, brief: text.slice(0, 1000) },
    });
    await sendText(
      env,
      chatId,
      "<b>Langkah 4 dari 4 — Kontak Lanjutan</b>\n\nTerima kasih! Tekan tombol <b>Gunakan Akun Telegram Ini</b> di bawah, atau ketikkan nomor WhatsApp / email opsional.",
      contactKb()
    );
    return;
  }
  if (session.current_step === "ask_contact") {
    await finalizeTicket(env, user, chatId, text.slice(0, 200));
    return;
  }
  if (session.current_step === "ask_segment" || session.current_step === "ask_service") {
    await sendText(
      env,
      chatId,
      "Silakan pilih salah satu tombol di bawah untuk melanjutkan formulir konsultasi, atau ketik /batal untuk membatalkan.",
      session.current_step === "ask_segment" ? segmentKb() : serviceKb()
    );
    return;
  }

  // 5. Human handoff mode (pause bot auto-reply)
  if (session.mode === "human_active") {
    await logConversation(env, user, text, "", "human_active_forwarded");
    if (env.NOTIFY_ADMIN_ON_MESSAGE === "true") {
      const sender = user.username
        ? `${escapeHtml(user.first_name || "Pengguna")} (@${escapeHtml(user.username)})`
        : escapeHtml(user.first_name || "Pengguna");
      await notifyAdmins(
        env,
        user.id,
        `<b>Pesan Pelanggan (Mode Tim Aktif)</b>\n\n• <b>Pengirim:</b> ${sender}\n• <b>User ID:</b> <code>${user.id}</code>\n• <b>Pesan:</b> ${escapeHtml(text.slice(0, 400))}\n\n<i>Balas (Reply) pesan ini untuk membalas pelanggan.</i>`,
        null,
        true
      );
    }
    return;
  }

  // 6. Rule Engine + Cooldown Fallback + WIB Business Hours
  const rules = await listRules(env, true);
  const matched = matchRule(rules, text);
  let replyText = "";
  let status = "default_fallback";
  let shouldReply = true;

  if (matched) {
    replyText = matched.rule.response_text;
    status = "matched_rule";
  } else {
    const cooldownSec = Math.max(0, Number(env.FALLBACK_COOLDOWN_SECONDS) || 90);
    const lastMs = session.last_fallback_at ? Date.parse(session.last_fallback_at) : 0;
    if (lastMs && Date.now() - lastMs < cooldownSec * 1000) {
      shouldReply = false;
      status = "fallback_cooldown";
    } else {
      replyText = DEFAULT_FALLBACK;
      if (!isWithinBusinessHours(env.BUSINESS_HOURS_START, env.BUSINESS_HOURS_END)) {
        replyText += `\n\n${afterHoursNote(env)}`;
      }
      await updateSession(env, user.id, { last_fallback_at: new Date().toISOString() });
    }
  }

  await logConversation(env, user, text, shouldReply ? replyText : "", status);
  if (shouldReply) {
    await sendText(env, chatId, replyText, quickActionKb());
  }

  if (env.NOTIFY_ADMIN_ON_MESSAGE === "true") {
    const sender = user.username
      ? `${escapeHtml(user.first_name || "Pengguna")} (@${escapeHtml(user.username)})`
      : escapeHtml(user.first_name || "Pengguna");
    await notifyAdmins(
      env,
      user.id,
      `<b>Pesan Masuk Baru</b>\n\n` +
        `• <b>Pengirim:</b> ${sender}\n` +
        `• <b>User ID:</b> <code>${user.id}</code>\n` +
        `• <b>Status:</b> <code>${escapeHtml(status)}</code>\n` +
        `• <b>Pesan:</b> ${escapeHtml(text.slice(0, 400))}\n\n` +
        "<i>Balas (Reply) pesan ini untuk langsung membalas pelanggan.</i>",
      null,
      true
    );
  }
}

// ------------------------------------------------------------------
// Cloudflare Worker Entrypoint
// ------------------------------------------------------------------

export default {
  async fetch(request: Request, env: Env, ctx: { waitUntil(p: Promise<unknown>): void }): Promise<Response> {
    const url = new URL(request.url);

    if (request.method === "GET" && (url.pathname === "/" || url.pathname === "/health")) {
      return Response.json({
        ok: true,
        service: "gendigital-telegram-bot",
        version: APP_VERSION,
        status: "online",
      });
    }

    if (request.method === "POST" && url.pathname === "/webhook") {
      const providedSecret = request.headers.get("X-Telegram-Bot-Api-Secret-Token");
      const valid = await verifySecretToken(providedSecret, env.WEBHOOK_SECRET_TOKEN);
      if (!valid) {
        return Response.json({ ok: false, error: "Unauthorized" }, { status: 401 });
      }

      let update: TgUpdate;
      try {
        update = (await request.json()) as TgUpdate;
      } catch {
        return Response.json({ ok: false, error: "Invalid JSON" }, { status: 400 });
      }

      const task = (async () => {
        try {
          if (update.callback_query) {
            await handleCallback(env, update.callback_query);
          } else if (update.message) {
            await handleMessage(env, update.message);
          }
        } catch (err) {
          console.error(
            JSON.stringify({
              level: "error",
              event: "webhook_processing_error",
              update_id: update.update_id,
              error: err instanceof Error ? err.message : String(err),
            })
          );
        }
      })();

      ctx.waitUntil(task);
      return Response.json({ ok: true });
    }

    return Response.json({ ok: false, error: "Not Found" }, { status: 404 });
  },
};
