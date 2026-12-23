"""Response formatting (HTML-safe), message chunking, typing indicator, and delivery."""

from __future__ import annotations

import html
from typing import TYPE_CHECKING

from telegram import CallbackQuery, InlineKeyboardMarkup, Message
from telegram.constants import ChatAction, ParseMode
from telegram.error import BadRequest, TelegramError

from app.utils.logger import get_logger
from app.utils.time_utils import format_local_timestamp

if TYPE_CHECKING:
    from app.database.models import ConsultationTicketRecord

logger = get_logger(__name__)

TELEGRAM_MAX_MESSAGE_LENGTH = 4096
SAFE_CHUNK_LENGTH = 3900

DEFAULT_BOT_REPLY = (
    "Terima kasih atas pesan Anda. Saat ini saya belum menemukan jawaban otomatis "
    "yang pas untuk pertanyaan tersebut.\n\n"
    "Silakan pilih menu di bawah ini untuk melihat layanan kami, memulai konsultasi "
    "gratis, atau terhubung langsung dengan tim Gendigital.id."
)

EMPTY_MESSAGE_REPLY = (
    "Pesan Anda terlihat kosong.\n\n"
    "Silakan tuliskan pertanyaan Anda atau gunakan /menu untuk membuka menu interaktif."
)

UNSUPPORTED_MESSAGE_REPLY = (
    "Terima kasih, lampiran Anda sudah kami terima dan dicatat untuk tim Gendigital.id.\n\n"
    "Jika ada penjelasan tambahan, silakan tuliskan dalam bentuk pesan teks atau gunakan /menu."
)

RATE_LIMIT_REPLY = (
    "Anda mengirim pesan terlalu cepat. Mohon tunggu sebentar sebelum mengirim pesan kembali."
)


def escape_html(value: object | None) -> str:
    """Escape dynamic text safely for Telegram HTML ParseMode."""
    if value is None:
        return ""
    return html.escape(str(value), quote=True)


def split_telegram_message(
    text: str,
    max_length: int = SAFE_CHUNK_LENGTH,
) -> list[str]:
    """Split long text into safe Telegram chunks without exceeding max_length."""
    if len(text) <= max_length:
        return [text]

    chunks: list[str] = []
    remaining = text
    while len(remaining) > max_length:
        split_at = remaining.rfind("\n\n", 0, max_length)
        if split_at == -1:
            split_at = remaining.rfind("\n", 0, max_length)
        if split_at == -1:
            split_at = remaining.rfind(" ", 0, max_length)
        if split_at <= 0:
            split_at = max_length

        chunk = remaining[:split_at].strip()
        if chunk:
            chunks.append(chunk)
        remaining = remaining[split_at:].strip()

    if remaining:
        chunks.append(remaining)

    return chunks or [text[:max_length]]


class ResponseService:
    """Formats HTML-safe responses and sends/edits messages safely via Telegram."""

    # ------------------------------------------------------------------
    # Message Builders (Gendigital.id — Universal & Professional Tone)
    # ------------------------------------------------------------------

    @staticmethod
    def build_start_message(
        first_name: str | None = None,
        *,
        brand_name: str = "Gendigital.id",
        website_url: str = "https://gendigital-web.gendigital-id.workers.dev/",
    ) -> str:
        """Build the /start welcome message (FR-002)."""
        safe_brand = escape_html(brand_name)
        safe_name = escape_html(first_name) if first_name else ""
        greeting = f"Halo, <b>{safe_name}</b>!" if safe_name else "Halo!"
        return (
            f"{greeting} Selamat datang di <b>{safe_brand} — Solusi Aplikasi Digital</b>.\n\n"
            "Kami membantu pelaku usaha/UMKM, instansi pemerintah maupun swasta, "
            "mahasiswa/riset, komunitas, hingga pengguna umum merancang solusi digital "
            "melalui <b>Web App/PWA</b>, <b>AI &amp; Computer Vision (OCR)</b>, serta "
            "<b>Otomasi Sistem</b>.\n\n"
            "Silakan pilih menu di bawah ini, atau langsung tuliskan kebutuhan Anda.\n"
            f"Website resmi: {escape_html(website_url)}\n\n"
            "<i>Catatan privasi: Riwayat percakapan dicatat untuk membantu pelayanan &amp; "
            "tindak lanjut. Ketik /hapusdata kapan saja untuk informasi penghapusan data.</i>"
        )

    @staticmethod
    def build_help_message(
        *,
        brand_name: str = "Gendigital.id",
        business_hours_start: str = "08:00",
        business_hours_end: str = "20:00",
    ) -> str:
        """Build the /help guidance message (FR-003)."""
        return (
            f"<b>Panduan Penggunaan Bot {escape_html(brand_name)}</b>\n\n"
            "<b>Perintah yang tersedia:</b>\n"
            "• /start — Mulai interaksi &amp; buka menu utama\n"
            "• /menu — Tampilkan menu interaktif layanan\n"
            "• /batal — Batalkan pengisian formulir konsultasi\n"
            "• /help — Tampilkan panduan ini\n"
            "• /status — Periksa status operasional bot\n"
            "• /about — Informasi tentang layanan &amp; bot\n"
            "• /hapusdata — Informasi permintaan penghapusan data\n\n"
            "<b>Cara interaksi:</b>\n"
            "Gunakan tombol menu interaktif atau kirim pesan teks (misalnya tentang "
            "<i>layanan, portofolio, promo konsultasi, jam operasional,</i> atau <i>kontak</i>).\n\n"
            f"<b>Jam operasional tim:</b> {escape_html(business_hours_start)}–"
            f"{escape_html(business_hours_end)} WIB."
        )

    @staticmethod
    def build_services_message(
        *,
        brand_name: str = "Gendigital.id",
        website_url: str = "https://gendigital-web.gendigital-id.workers.dev/",
    ) -> str:
        """Build the 'Layanan Kami' submenu message."""
        return (
            f"<b>Layanan {escape_html(brand_name)} — Solusi Aplikasi Digital</b>\n\n"
            "Terbuka untuk pelaku usaha, instansi, mahasiswa/riset, komunitas, dan umum:\n\n"
            "<b>1. Web App, Website &amp; PWA</b>\n"
            "Pengembangan aplikasi web responsif, portal informasi, sistem operasional, "
            "hingga Progressive Web App (PWA).\n\n"
            "<b>2. AI &amp; Computer Vision (termasuk OCR)</b>\n"
            "Integrasi AI, pengolahan citra, dan Optical Character Recognition (OCR) "
            "untuk ekstraksi dan analisis dokumen otomatis.\n\n"
            "<b>3. Otomasi Sistem</b>\n"
            "Integrasi notifikasi WhatsApp, laporan PDF otomatis, bot layanan, hingga "
            "deployment terstruktur menggunakan Docker.\n\n"
            f"Info lengkap: {escape_html(website_url)}"
        )

    @staticmethod
    def build_portfolio_message(*, highlight: str | None = None) -> str:
        """Build the 'Portofolio Proyek' submenu message with exact repository URLs."""
        intro = (
            "<b>Portofolio Proyek Terkurasi — Gendigital.id</b>\n\n"
            "Berikut beberapa karya &amp; produk yang telah kami bangun:\n\n"
        )
        if highlight == "hpp":
            intro = (
                "<b>Sorotan Proyek: HPP &amp; Pricing Smart</b>\n"
                "Produk resmi Gendigital.id untuk membantu perhitungan HPP &amp; strategi harga.\n"
                "https://github.com/Shdyt13/Aplikasi-Cek-HPP\n\n"
                "<b>Daftar lengkap portofolio kami:</b>\n\n"
            )

        projects = (
            "1. <b>HPP &amp; Pricing Smart</b> <i>(Produk resmi Gendigital.id)</i>\n"
            "   https://github.com/Shdyt13/Aplikasi-Cek-HPP\n\n"
            "2. <b>Smart Inventory Management</b> <i>(Produk resmi Gendigital.id)</i>\n"
            "   https://github.com/Shdyt13/smart-inventory-manajement\n\n"
            "3. <b>Sistem Monitoring Toko</b>\n"
            "   https://github.com/Shdyt13/Sistem-Monitoring-Toko\n\n"
            "4. <b>Comparative OCR Analysis</b>\n"
            "   https://github.com/Shdyt13/comparative-ocr-analysis\n\n"
            "5. <b>SIPADU (Sistem Pengaduan Masyarakat)</b>\n"
            "   https://github.com/Shdyt13/Sistem-Informasi-Pengaduan-Masyarakat-SIPADU-\n\n"
            "6. <b>Benan Island Resort Booking</b> <i>(status: prototipe)</i>\n"
            "   https://github.com/Shdyt13/benan-resort-booking"
        )
        return intro + projects

    @staticmethod
    def build_promo_message() -> str:
        """Build the 'Promo Aktif' submenu message."""
        return (
            "<b>Promo Aktif — Konsultasi &amp; Diskusi Sistem Gratis</b>\n\n"
            "Saat ini <b>Gendigital.id</b> membuka sesi <b>Konsultasi &amp; Diskusi Sistem Gratis</b> "
            "tanpa biaya awal.\n\n"
            "Anda dapat mendiskusikan:\n"
            "• Ide aplikasi web, AI/OCR, atau otomasi alur kerja.\n"
            "• Kendala sistem yang sedang dihadapi.\n"
            "• Pemetaan kebutuhan awal sebelum menentukan ruang lingkup pengembangan.\n\n"
            "Tekan <b>Mulai Konsultasi Gratis</b> di bawah untuk mengisi ringkasan kebutuhan Anda."
        )

    @staticmethod
    def build_faq_message(
        *,
        business_hours_start: str = "08:00",
        business_hours_end: str = "20:00",
        contact_telegram_url: str = "https://t.me/gendigital_id",
    ) -> str:
        """Build the 'FAQ & Cara Kerja' submenu message."""
        return (
            "<b>FAQ &amp; Cara Kerja Gendigital.id</b>\n\n"
            "<b>Bagaimana alur pengerjaannya?</b>\n"
            "1. Diskusi kebutuhan &amp; pemetaan masalah (gratis).\n"
            "2. Penyusunan konsep &amp; ruang lingkup yang disepakati.\n"
            "3. Pengembangan bertahap dengan laporan progres berkala.\n"
            "4. Uji coba, penyesuaian, dan serah terima sistem.\n\n"
            "<b>Bagaimana estimasi biaya &amp; waktu?</b>\n"
            "Menyesuaikan kompleksitas dan kebutuhan masing-masing proyek—silakan "
            "mulai konsultasi gratis agar kami dapat memetakan secara transparan.\n\n"
            f"<b>Jam operasional tim:</b> {escape_html(business_hours_start)}–"
            f"{escape_html(business_hours_end)} WIB.\n"
            f"<b>Kontak Telegram:</b> {escape_html(contact_telegram_url)}"
        )

    @staticmethod
    def build_after_hours_note(
        business_hours_start: str = "08:00",
        business_hours_end: str = "20:00",
    ) -> str:
        """Friendly expectation note when contacting outside WIB business hours."""
        return (
            f"<i>Catatan: Saat ini di luar jam operasional tim "
            f"({escape_html(business_hours_start)}–{escape_html(business_hours_end)} WIB). "
            "Pesan Anda tetap tercatat rapi dan akan kami tindak lanjuti pada jam operasional berikutnya.</i>"
        )

    @staticmethod
    def build_human_handoff_message(
        *,
        is_open: bool = True,
        business_hours_start: str = "08:00",
        business_hours_end: str = "20:00",
        contact_telegram_url: str = "https://t.me/gendigital_id",
    ) -> str:
        """Inform user that their chat is now routed to the human team."""
        lines = [
            "<b>Terhubung dengan Tim Gendigital.id</b>",
            "",
            "Mode balasan otomatis saya jeda sementara agar Anda dapat berdiskusi "
            "langsung dengan tim kami di chat ini.",
            "",
            "Silakan tuliskan pesan, pertanyaan, atau kirimkan lampiran Anda di sini. "
            f"Anda juga dapat menghubungi langsung melalui {escape_html(contact_telegram_url)}.",
        ]
        if not is_open:
            lines.extend(
                [
                    "",
                    ResponseService.build_after_hours_note(
                        business_hours_start, business_hours_end
                    ),
                ]
            )
        lines.extend(
            [
                "",
                "<i>Ketik /menu kapan saja jika ingin membuka kembali menu otomatis.</i>",
            ]
        )
        return "\n".join(lines)

    @staticmethod
    def build_ticket_confirmation_message(
        ticket: ConsultationTicketRecord,
        *,
        is_open: bool = True,
        business_hours_start: str = "08:00",
        business_hours_end: str = "20:00",
    ) -> str:
        """Build user-facing confirmation card after completing the 4-step intake."""
        lines = [
            "<b>Permintaan Konsultasi Berhasil Dicatat</b>",
            "",
            f"• <b>Kode Tiket:</b> <code>{escape_html(ticket.ticket_code)}</code>",
            f"• <b>Kalangan:</b> {escape_html(ticket.segment)}",
            f"• <b>Kebutuhan:</b> {escape_html(ticket.service_type)}",
            f"• <b>Ringkasan:</b> {escape_html(ticket.brief)}",
            f"• <b>Kontak:</b> {escape_html(ticket.contact_info)}",
            "",
            "Terima kasih! Tim <b>Gendigital.id</b> akan segera meninjau permintaan Anda "
            "dan menghubungi Anda kembali melalui chat ini atau kontak yang dicantumkan.",
        ]
        if not is_open:
            lines.extend(
                [
                    "",
                    ResponseService.build_after_hours_note(
                        business_hours_start, business_hours_end
                    ),
                ]
            )
        lines.extend(
            [
                "",
                "<i>Gunakan /menu kapan saja untuk melihat informasi lainnya.</i>",
            ]
        )
        return "\n".join(lines)

    @staticmethod
    def build_admin_ticket_card(
        ticket: ConsultationTicketRecord,
        *,
        tz_name: str = "Asia/Jakarta",
    ) -> str:
        """Build structured HTML ticket notification card for admins."""
        sender = escape_html(ticket.full_name or "Pengguna")
        if ticket.username:
            sender = f"{sender} (@{escape_html(ticket.username)})"
        ts = escape_html(format_local_timestamp(ticket.created_at, tz_name=tz_name))
        return (
            "<b>Tiket Konsultasi Baru</b>\n\n"
            f"• <b>Kode:</b> <code>{escape_html(ticket.ticket_code)}</code>\n"
            f"• <b>Pengirim:</b> {sender}\n"
            f"• <b>User ID:</b> <code>{ticket.user_id}</code>\n"
            f"• <b>Kalangan:</b> {escape_html(ticket.segment)}\n"
            f"• <b>Layanan:</b> {escape_html(ticket.service_type)}\n"
            f"• <b>Kontak:</b> {escape_html(ticket.contact_info)}\n"
            f"• <b>Waktu:</b> {ts}\n\n"
            f"<b>Ringkasan Kebutuhan:</b>\n{escape_html(ticket.brief)}\n\n"
            "<i>Balas (Reply) pesan ini langsung di Telegram untuk membalas pelanggan.</i>"
        )

    @staticmethod
    def build_data_deletion_message(
        *,
        contact_telegram_url: str = "https://t.me/gendigital_id",
    ) -> str:
        """Explain data privacy and record deletion request flow (/hapusdata)."""
        return (
            "<b>Permintaan Penghapusan Data</b>\n\n"
            "Kami menghormati privasi data Anda. Permintaan penghapusan riwayat percakapan "
            "atau data tiket konsultasi dapat diajukan langsung kepada tim kami.\n\n"
            "Permintaan Anda baru saja kami teruskan ke admin untuk ditindaklanjuti. "
            f"Jika diperlukan konfirmasi tambahan, Anda juga dapat menghubungi "
            f"{escape_html(contact_telegram_url)}."
        )

    @staticmethod
    def build_attachment_ack_message(
        attachment_kind: str,
        *,
        is_human_active: bool = False,
        is_open: bool = True,
        business_hours_start: str = "08:00",
        business_hours_end: str = "20:00",
    ) -> str:
        """Friendly acknowledgement when user sends photo/document/voice/sticker."""
        safe_kind = escape_html(attachment_kind)
        if is_human_active:
            text = (
                f"Terima kasih, lampiran ({safe_kind}) Anda sudah kami terima dan "
                "diteruskan ke tim Gendigital.id."
            )
        else:
            text = (
                f"Terima kasih, lampiran ({safe_kind}) Anda sudah kami terima dan dicatat "
                "untuk tim Gendigital.id.\n\n"
                "Jika ada keterangan tambahan, silakan tuliskan dalam pesan teks atau "
                "gunakan /menu untuk memulai konsultasi."
            )
        if not is_open:
            text += "\n\n" + ResponseService.build_after_hours_note(
                business_hours_start, business_hours_end
            )
        return text

    @staticmethod
    def build_default_reply() -> str:
        """Return default automatic reply text."""
        return DEFAULT_BOT_REPLY

    @staticmethod
    def build_empty_message_reply() -> str:
        """Return reply text when incoming text is empty or whitespace-only."""
        return EMPTY_MESSAGE_REPLY

    @staticmethod
    def build_unsupported_message_reply() -> str:
        """Return reply text when incoming message is not plain text."""
        return UNSUPPORTED_MESSAGE_REPLY

    # ------------------------------------------------------------------
    # Safe Delivery Helpers (HTML + Typing + Splitting + Edit Fallback)
    # ------------------------------------------------------------------

    async def send_typing(self, message: Message | None) -> None:
        """Send a brief 'typing...' chat action if chat object supports it."""
        if message is None:
            return
        chat = getattr(message, "chat", None)
        send_action = getattr(chat, "send_action", None)
        if callable(send_action):
            try:
                await send_action(ChatAction.TYPING)
            except TelegramError:
                pass

    async def send_reply(
        self,
        message: Message | None,
        text: str,
        *,
        reply_markup: InlineKeyboardMarkup | None = None,
        parse_mode: str | None = ParseMode.HTML,
        show_typing: bool = True,
    ) -> bool:
        """Safely send an HTML-formatted text reply with chunking and typing action."""
        if message is None:
            logger.warning("Tidak dapat mengirim balasan karena objek message kosong.")
            return False

        if show_typing:
            await self.send_typing(message)

        chunks = split_telegram_message(text)
        try:
            for idx, chunk in enumerate(chunks):
                is_last = idx == len(chunks) - 1
                kwargs: dict[str, object] = {}
                if parse_mode is not None:
                    kwargs["parse_mode"] = parse_mode
                if is_last and reply_markup is not None:
                    kwargs["reply_markup"] = reply_markup

                try:
                    await message.reply_text(chunk, **kwargs)
                except TypeError:
                    # Compatibility fallback for simplified test AsyncMocks
                    if is_last and reply_markup is not None:
                        await message.reply_text(chunk, reply_markup=reply_markup)
                    else:
                        await message.reply_text(chunk)
            return True
        except TelegramError as exc:
            logger.error("Gagal mengirim balasan ke Telegram API: %s", exc)
            return False

    async def edit_or_send(
        self,
        query: CallbackQuery,
        text: str,
        *,
        reply_markup: InlineKeyboardMarkup | None = None,
        parse_mode: str | None = ParseMode.HTML,
    ) -> bool:
        """Edit callback query message cleanly; fallback to sending a new message."""
        chunks = split_telegram_message(text)
        first_chunk = chunks[0]

        try:
            await query.edit_message_text(
                first_chunk,
                parse_mode=parse_mode,
                reply_markup=reply_markup if len(chunks) == 1 else None,
            )
            if len(chunks) > 1 and query.message is not None:
                for idx, extra in enumerate(chunks[1:]):
                    is_last = idx == len(chunks) - 2
                    await query.message.reply_text(
                        extra,
                        parse_mode=parse_mode,
                        reply_markup=reply_markup if is_last else None,
                    )
            return True
        except BadRequest as exc:
            if "message is not modified" in str(exc).lower():
                return True
            logger.warning("Tidak dapat mengedit pesan menu, fallback kirim baru: %s", exc)
            return await self.send_reply(
                query.message,
                text,
                reply_markup=reply_markup,
                parse_mode=parse_mode,
                show_typing=False,
            )
        except TelegramError as exc:
            logger.error("Gagal memperbarui pesan callback: %s", exc)
            return False
