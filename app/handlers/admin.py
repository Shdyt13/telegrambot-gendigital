"""Admin management commands (FR-009), ticket leads, handoff controls, and system info."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone

from telegram import Update
from telegram.constants import ParseMode
from telegram.error import TelegramError
from telegram.ext import ContextTypes

from app.database.models import DatabaseRepository
from app.handlers.menu import (
    get_response_service_from_context,
    get_settings_from_context,
    is_admin_user,
)
from app.services.ai_service import AIService
from app.services.auto_reply import AutoReplyEngine
from app.services.response_service import escape_html
from app.utils.error_monitor import ErrorMonitor
from app.utils.logger import get_logger
from app.utils.time_utils import format_local_timestamp

logger = get_logger(__name__)

APP_VERSION = "2.0.0"

ACCESS_DENIED_MESSAGE = (
    "Akses ditolak. Perintah ini hanya dapat dijalankan oleh administrator."
)


def _is_authorized_admin(update: Update, context: ContextTypes.DEFAULT_TYPE) -> bool:
    """Verify administrator privileges strictly via Telegram User ID (FR-009)."""
    user = update.effective_user
    return is_admin_user(user.id if user else None, context)


def _reload_engine(context: ContextTypes.DEFAULT_TYPE, repo: DatabaseRepository) -> None:
    bot_data = getattr(context, "bot_data", None)
    if not isinstance(bot_data, dict):
        return
    engine = bot_data.get("auto_reply_engine")
    if isinstance(engine, AutoReplyEngine):
        engine.reload_from_repository(repo)


# ------------------------------------------------------------------
# Public System Commands (Section 7.2)
# ------------------------------------------------------------------


async def status_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Display bot operational status (/status)."""
    response_service = get_response_service_from_context(context)
    settings = get_settings_from_context(context)
    bot_data = getattr(context, "bot_data", None) or {}

    repo = bot_data.get("db_repository")
    ai_service = bot_data.get("ai_service")
    started_at = bot_data.get("started_at")

    active_rules = (
        len(repo.list_rules(active_only=True))
        if isinstance(repo, DatabaseRepository)
        else 0
    )
    ai_status = (
        "Aktif"
        if isinstance(ai_service, AIService) and ai_service.is_enabled
        else "Nonaktif"
    )
    uptime_line = ""
    if isinstance(started_at, datetime):
        delta = datetime.now(timezone.utc) - started_at
        minutes, seconds = divmod(int(delta.total_seconds()), 60)
        hours, minutes = divmod(minutes, 60)
        uptime_line = f"\n• <b>Uptime:</b> {hours}j {minutes}m {seconds}d"

    brand = escape_html(settings.brand_name if settings else "Gendigital.id")
    hours_str = (
        f"{escape_html(settings.business_hours_start)}–{escape_html(settings.business_hours_end)} WIB"
        if settings
        else "08:00–20:00 WIB"
    )
    text = (
        f"<b>Status Bot {brand}</b>\n\n"
        "• <b>Status Bot:</b> Online\n"
        f"• <b>Versi:</b> {APP_VERSION}\n"
        f"• <b>Aturan Aktif:</b> {active_rules}\n"
        f"• <b>Integrasi AI:</b> {ai_status}\n"
        f"• <b>Jam Operasional:</b> {hours_str}"
        f"{uptime_line}"
    )
    await response_service.send_reply(update.effective_message, text)


async def about_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Display information about the bot and Gendigital.id (/about)."""
    response_service = get_response_service_from_context(context)
    settings = get_settings_from_context(context)
    brand = escape_html(settings.brand_name if settings else "Gendigital.id")
    website = escape_html(
        settings.website_url
        if settings
        else "https://gendigital-web.gendigital-id.workers.dev/"
    )
    contact = escape_html(
        settings.contact_telegram_url if settings else "https://t.me/gendigital_id"
    )
    text = (
        f"<b>Telegram Auto Reply Bot — {brand} v{APP_VERSION}</b>\n\n"
        "Asisten layanan pelanggan otomatis berbasis Python &amp; Telegram Bot API "
        "untuk <b>Gendigital.id — Solusi Aplikasi Digital</b>.\n\n"
        f"• Website: {website}\n"
        f"• Kontak Telegram: {contact}"
    )
    await response_service.send_reply(update.effective_message, text)


# ------------------------------------------------------------------
# Admin Commands (FR-009, TC-009)
# ------------------------------------------------------------------


async def admin_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """List available administrator commands (/admin)."""
    response_service = get_response_service_from_context(context)
    if not _is_authorized_admin(update, context):
        await response_service.send_reply(update.effective_message, ACCESS_DENIED_MESSAGE)
        return

    text = (
        "<b>Panel Admin Gendigital.id</b>\n\n"
        "<b>Pelayanan &amp; Tiket:</b>\n"
        "• /leads [status|jumlah] — Daftar tiket konsultasi\n"
        "• /inbox [jumlah] — Pesan masuk terbaru &amp; mode sesi\n"
        "• /reply &lt;user_id|ticket_code&gt; &lt;pesan&gt; — Balas pelanggan manual\n"
        "• /pause &lt;user_id&gt; — Jeda auto-reply (mode human_active)\n"
        "• /resume &lt;user_id&gt; — Aktifkan kembali auto-reply (mode bot)\n\n"
        "<b>Aturan &amp; Monitoring:</b>\n"
        "• /stats — Statistik pengguna, percakapan, tiket, aturan, &amp; error\n"
        "• /rules — Daftar semua aturan balasan\n"
        "• /addrule nama|prioritas|kw1,kw2|balasan — Tambah aturan baru\n"
        "• /togglerule nama on|off — Aktifkan/nonaktifkan aturan\n"
        "• /delrule nama — Hapus aturan balasan\n"
        "• /errors — Ringkasan error sistem terbaru"
    )
    await response_service.send_reply(update.effective_message, text)


async def stats_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Display bot usage statistics (/stats)."""
    response_service = get_response_service_from_context(context)
    if not _is_authorized_admin(update, context):
        await response_service.send_reply(update.effective_message, ACCESS_DENIED_MESSAGE)
        return

    bot_data = getattr(context, "bot_data", None) or {}
    repo = bot_data.get("db_repository")
    monitor = bot_data.get("error_monitor")

    if not isinstance(repo, DatabaseRepository):
        await response_service.send_reply(
            update.effective_message, "Database belum tersedia."
        )
        return

    total_users = repo.count_users()
    total_convs = repo.count_conversations()
    total_tickets = repo.count_tickets()
    new_tickets = repo.count_tickets(status="new")
    all_rules = repo.list_rules(active_only=False)
    active_rules = sum(1 for r in all_rules if r.is_active)
    total_errors = monitor.total_errors if isinstance(monitor, ErrorMonitor) else 0

    text = (
        "<b>Statistik Penggunaan Bot</b>\n\n"
        f"• <b>Total Pengguna:</b> {total_users}\n"
        f"• <b>Total Percakapan Tercatat:</b> {total_convs}\n"
        f"• <b>Tiket Konsultasi:</b> {total_tickets} total ({new_tickets} baru)\n"
        f"• <b>Aturan Balasan:</b> {active_rules} aktif / {len(all_rules)} total\n"
        f"• <b>Total Error Tercatat:</b> {total_errors}"
    )
    await response_service.send_reply(update.effective_message, text)


async def rules_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """List all configured auto-reply rules (/rules)."""
    response_service = get_response_service_from_context(context)
    if not _is_authorized_admin(update, context):
        await response_service.send_reply(update.effective_message, ACCESS_DENIED_MESSAGE)
        return

    bot_data = getattr(context, "bot_data", None) or {}
    repo = bot_data.get("db_repository")
    if not isinstance(repo, DatabaseRepository):
        await response_service.send_reply(
            update.effective_message, "Database belum tersedia."
        )
        return

    rules = repo.list_rules(active_only=False)
    if not rules:
        await response_service.send_reply(
            update.effective_message, "Belum ada aturan balasan yang tersimpan."
        )
        return

    lines = ["<b>Daftar Aturan Balasan:</b>"]
    for rule in rules:
        status_label = "ON" if rule.is_active else "OFF"
        kw_preview = ", ".join(rule.keywords[:4])
        if len(rule.keywords) > 4:
            kw_preview += ", ..."
        lines.append(
            f"• <b>{escape_html(rule.rule_name)}</b> [{status_label}] "
            f"(prio={rule.priority}): <code>{escape_html(kw_preview)}</code>"
        )

    await response_service.send_reply(update.effective_message, "\n".join(lines))


async def addrule_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Add a new auto-reply rule (/addrule nama|prioritas|kw1,kw2|balasan)."""
    response_service = get_response_service_from_context(context)
    if not _is_authorized_admin(update, context):
        await response_service.send_reply(update.effective_message, ACCESS_DENIED_MESSAGE)
        return

    bot_data = getattr(context, "bot_data", None) or {}
    repo = bot_data.get("db_repository")
    if not isinstance(repo, DatabaseRepository):
        await response_service.send_reply(
            update.effective_message, "Database belum tersedia."
        )
        return

    raw_args = " ".join(getattr(context, "args", None) or []).strip()
    parts = [p.strip() for p in raw_args.split("|", maxsplit=3)]
    if len(parts) != 4 or not all(parts):
        await response_service.send_reply(
            update.effective_message,
            "Format salah. Gunakan:\n<code>/addrule nama|prioritas|kw1,kw2|teks balasan</code>",
        )
        return

    rule_name, prio_str, kw_str, response_text = parts
    try:
        priority = int(prio_str)
    except ValueError:
        await response_service.send_reply(
            update.effective_message, "Prioritas harus berupa angka bulat."
        )
        return

    keywords = [kw.strip() for kw in kw_str.split(",") if kw.strip()]
    if not keywords:
        await response_service.send_reply(
            update.effective_message, "Minimal satu kata kunci harus diisi."
        )
        return

    try:
        created = repo.create_rule(
            rule_name=rule_name,
            response_text=response_text,
            keywords=keywords,
            priority=priority,
        )
    except sqlite3.IntegrityError:
        await response_service.send_reply(
            update.effective_message,
            f"Aturan <b>{escape_html(rule_name)}</b> sudah ada. Gunakan nama lain atau hapus dulu.",
        )
        return

    _reload_engine(context, repo)
    logger.info("Admin menambahkan aturan baru: %s", created.rule_name)
    await response_service.send_reply(
        update.effective_message,
        f"Aturan <b>{escape_html(created.rule_name)}</b> berhasil ditambahkan dan langsung aktif.",
    )


async def togglerule_command(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    """Enable or disable a rule (/togglerule nama on|off)."""
    response_service = get_response_service_from_context(context)
    if not _is_authorized_admin(update, context):
        await response_service.send_reply(update.effective_message, ACCESS_DENIED_MESSAGE)
        return

    bot_data = getattr(context, "bot_data", None) or {}
    repo = bot_data.get("db_repository")
    if not isinstance(repo, DatabaseRepository):
        await response_service.send_reply(
            update.effective_message, "Database belum tersedia."
        )
        return

    args = list(getattr(context, "args", None) or [])
    if len(args) != 2 or args[1].lower() not in {"on", "off"}:
        await response_service.send_reply(
            update.effective_message,
            "Format salah. Gunakan: <code>/togglerule nama on|off</code>",
        )
        return

    rule_name = args[0].strip()
    is_active = args[1].lower() == "on"
    updated = repo.set_rule_active(rule_name, is_active)
    if not updated:
        await response_service.send_reply(
            update.effective_message,
            f"Aturan <b>{escape_html(rule_name)}</b> tidak ditemukan.",
        )
        return

    _reload_engine(context, repo)
    state_label = "diaktifkan" if is_active else "dinonaktifkan"
    await response_service.send_reply(
        update.effective_message,
        f"Aturan <b>{escape_html(rule_name)}</b> berhasil {state_label}.",
    )


async def delrule_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Delete an existing rule (/delrule nama)."""
    response_service = get_response_service_from_context(context)
    if not _is_authorized_admin(update, context):
        await response_service.send_reply(update.effective_message, ACCESS_DENIED_MESSAGE)
        return

    bot_data = getattr(context, "bot_data", None) or {}
    repo = bot_data.get("db_repository")
    if not isinstance(repo, DatabaseRepository):
        await response_service.send_reply(
            update.effective_message, "Database belum tersedia."
        )
        return

    args = list(getattr(context, "args", None) or [])
    if len(args) != 1 or not args[0].strip():
        await response_service.send_reply(
            update.effective_message,
            "Format salah. Gunakan: <code>/delrule nama</code>",
        )
        return

    rule_name = args[0].strip()
    deleted = repo.delete_rule(rule_name)
    if not deleted:
        await response_service.send_reply(
            update.effective_message,
            f"Aturan <b>{escape_html(rule_name)}</b> tidak ditemukan.",
        )
        return

    _reload_engine(context, repo)
    await response_service.send_reply(
        update.effective_message,
        f"Aturan <b>{escape_html(rule_name)}</b> berhasil dihapus.",
    )


async def errors_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Display recent system error summary (/errors)."""
    response_service = get_response_service_from_context(context)
    if not _is_authorized_admin(update, context):
        await response_service.send_reply(update.effective_message, ACCESS_DENIED_MESSAGE)
        return

    bot_data = getattr(context, "bot_data", None) or {}
    monitor = bot_data.get("error_monitor")
    if not isinstance(monitor, ErrorMonitor) or monitor.total_errors == 0:
        await response_service.send_reply(
            update.effective_message, "Tidak ada error sistem yang tercatat."
        )
        return

    lines = [f"<b>Ringkasan Error (Total: {monitor.total_errors}):</b>"]
    for ev in monitor.recent_errors(limit=5):
        lines.append(
            f"• [{escape_html(ev.timestamp)}] <b>{escape_html(ev.error_type)}</b>: "
            f"{escape_html(ev.message)}"
        )

    await response_service.send_reply(update.effective_message, "\n".join(lines))


async def inbox_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Display recent incoming user messages with WIB timestamp and session mode (/inbox)."""
    response_service = get_response_service_from_context(context)
    if not _is_authorized_admin(update, context):
        await response_service.send_reply(update.effective_message, ACCESS_DENIED_MESSAGE)
        return

    bot_data = getattr(context, "bot_data", None) or {}
    repo = bot_data.get("db_repository")
    if not isinstance(repo, DatabaseRepository):
        await response_service.send_reply(
            update.effective_message, "Database belum tersedia."
        )
        return

    limit = 5
    args = list(getattr(context, "args", None) or [])
    if args:
        try:
            limit = max(1, min(20, int(args[0])))
        except ValueError:
            await response_service.send_reply(
                update.effective_message,
                "Format salah. Gunakan: <code>/inbox [1-20]</code>",
            )
            return

    recent = repo.get_recent_conversations(limit=limit)
    if not recent:
        await response_service.send_reply(
            update.effective_message, "Belum ada pesan masuk yang tercatat."
        )
        return

    settings = get_settings_from_context(context)
    tz_name = settings.timezone if settings else "Asia/Jakarta"

    blocks = [f"<b>Inbox — {len(recent)} Pesan Terbaru</b>"]
    for item in recent:
        sender = escape_html(item.first_name or "Pengguna")
        if item.username:
            sender = f"{sender} (@{escape_html(item.username)})"
        ts = escape_html(format_local_timestamp(item.created_at, tz_name=tz_name))
        incoming_preview = escape_html(item.incoming_message[:140])
        blocks.append(
            "──────────────\n"
            f"<b>{sender}</b> | ID: <code>{item.telegram_id}</code>\n"
            f"Waktu: {ts} | Mode: <code>{escape_html(item.session_mode)}</code>\n"
            f"Pesan: {incoming_preview}\n"
            f"Status: <code>{escape_html(item.status)}</code>"
        )

    await response_service.send_reply(update.effective_message, "\n\n".join(blocks))


async def leads_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """List recent consultation tickets (/leads [status|jumlah])."""
    response_service = get_response_service_from_context(context)
    if not _is_authorized_admin(update, context):
        await response_service.send_reply(update.effective_message, ACCESS_DENIED_MESSAGE)
        return

    bot_data = getattr(context, "bot_data", None) or {}
    repo = bot_data.get("db_repository")
    if not isinstance(repo, DatabaseRepository):
        await response_service.send_reply(
            update.effective_message, "Database belum tersedia."
        )
        return

    status_filter: str | None = None
    limit = 10
    valid_statuses = {"new", "in_review", "replied", "closed"}
    args = list(getattr(context, "args", None) or [])
    if args:
        arg = args[0].strip().lower()
        if arg in valid_statuses:
            status_filter = arg
        else:
            try:
                limit = max(1, min(20, int(arg)))
            except ValueError:
                await response_service.send_reply(
                    update.effective_message,
                    "Format salah. Gunakan <code>/leads [new|in_review|replied|closed|1-20]</code>.",
                )
                return

    tickets = repo.list_tickets(status=status_filter, limit=limit)
    if not tickets:
        await response_service.send_reply(
            update.effective_message, "Belum ada tiket konsultasi yang sesuai."
        )
        return

    settings = get_settings_from_context(context)
    tz_name = settings.timezone if settings else "Asia/Jakarta"

    header = (
        f"<b>Daftar Tiket Konsultasi (status: {escape_html(status_filter)})</b>"
        if status_filter
        else f"<b>Daftar {len(tickets)} Tiket Konsultasi Terbaru</b>"
    )
    blocks = [header]
    for t in tickets:
        sender = escape_html(t.full_name or "Pengguna")
        if t.username:
            sender = f"{sender} (@{escape_html(t.username)})"
        ts = escape_html(format_local_timestamp(t.created_at, tz_name=tz_name))
        blocks.append(
            "──────────────\n"
            f"<code>{escape_html(t.ticket_code)}</code> [<b>{escape_html(t.status)}</b>]\n"
            f"Pengirim: {sender} (ID: <code>{t.user_id}</code>)\n"
            f"Kalangan: {escape_html(t.segment)} | Layanan: {escape_html(t.service_type)}\n"
            f"Kontak: {escape_html(t.contact_info)} | {ts}\n"
            f"Brief: {escape_html(t.brief[:160])}"
        )

    await response_service.send_reply(update.effective_message, "\n\n".join(blocks))


async def reply_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Manually reply to a customer by user_id or ticket_code (/reply <target> <pesan>)."""
    response_service = get_response_service_from_context(context)
    if not _is_authorized_admin(update, context):
        await response_service.send_reply(update.effective_message, ACCESS_DENIED_MESSAGE)
        return

    bot_data = getattr(context, "bot_data", None) or {}
    repo = bot_data.get("db_repository")
    bot = getattr(context, "bot", None)
    if not isinstance(repo, DatabaseRepository) or bot is None:
        await response_service.send_reply(
            update.effective_message, "Layanan bot/database belum tersedia."
        )
        return

    args = list(getattr(context, "args", None) or [])
    if len(args) < 2:
        await response_service.send_reply(
            update.effective_message,
            "Format salah. Gunakan:\n<code>/reply &lt;user_id|ticket_code&gt; &lt;pesan&gt;</code>",
        )
        return

    target_raw = args[0].strip()
    message_body = " ".join(args[1:]).strip()
    ticket_code: str | None = None
    customer_id: int | None = None

    if target_raw.upper().startswith("GD-"):
        ticket = repo.get_ticket_by_code(target_raw)
        if ticket is None:
            await response_service.send_reply(
                update.effective_message,
                f"Tiket <code>{escape_html(target_raw)}</code> tidak ditemukan.",
            )
            return
        customer_id = ticket.user_id
        ticket_code = ticket.ticket_code
    else:
        try:
            customer_id = int(target_raw)
        except ValueError:
            await response_service.send_reply(
                update.effective_message,
                "Target harus berupa angka Telegram User ID atau kode tiket (mis. <code>GD-2026-0001</code>).",
            )
            return

    try:
        await bot.send_message(
            chat_id=customer_id,
            text=f"<b>Balasan dari Tim Gendigital.id:</b>\n\n{escape_html(message_body)}",
            parse_mode=ParseMode.HTML,
        )
        repo.set_user_mode(customer_id, "human_active")
        if ticket_code:
            repo.update_ticket_status(ticket_code, "replied")

        extra = f" (tiket <code>{escape_html(ticket_code)}</code> → <b>replied</b>)" if ticket_code else ""
        await response_service.send_reply(
            update.effective_message,
            f"Balasan berhasil dikirim ke <code>{customer_id}</code>{extra}.\n"
            "<i>Mode sesi pengguna diubah ke human_active.</i>",
        )
    except TelegramError as exc:
        logger.error("Gagal mengirim /reply ke %s: %s", customer_id, exc)
        await response_service.send_reply(
            update.effective_message,
            f"Gagal mengirim balasan: <code>{escape_html(exc)}</code>",
        )


async def pause_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Pause auto-reply for a specific user (/pause <user_id>)."""
    response_service = get_response_service_from_context(context)
    if not _is_authorized_admin(update, context):
        await response_service.send_reply(update.effective_message, ACCESS_DENIED_MESSAGE)
        return

    bot_data = getattr(context, "bot_data", None) or {}
    repo = bot_data.get("db_repository")
    if not isinstance(repo, DatabaseRepository):
        await response_service.send_reply(
            update.effective_message, "Database belum tersedia."
        )
        return

    args = list(getattr(context, "args", None) or [])
    if len(args) != 1:
        await response_service.send_reply(
            update.effective_message, "Format salah. Gunakan: <code>/pause user_id</code>"
        )
        return

    try:
        target_id = int(args[0].strip())
    except ValueError:
        await response_service.send_reply(
            update.effective_message, "User ID harus berupa angka."
        )
        return

    repo.set_user_mode(target_id, "human_active")
    await response_service.send_reply(
        update.effective_message,
        f"Auto-reply untuk user <code>{target_id}</code> dijeda (mode: <b>human_active</b>).",
    )


async def resume_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Resume auto-reply for a specific user (/resume <user_id>)."""
    response_service = get_response_service_from_context(context)
    if not _is_authorized_admin(update, context):
        await response_service.send_reply(update.effective_message, ACCESS_DENIED_MESSAGE)
        return

    bot_data = getattr(context, "bot_data", None) or {}
    repo = bot_data.get("db_repository")
    if not isinstance(repo, DatabaseRepository):
        await response_service.send_reply(
            update.effective_message, "Database belum tersedia."
        )
        return

    args = list(getattr(context, "args", None) or [])
    if len(args) != 1:
        await response_service.send_reply(
            update.effective_message, "Format salah. Gunakan: <code>/resume user_id</code>"
        )
        return

    try:
        target_id = int(args[0].strip())
    except ValueError:
        await response_service.send_reply(
            update.effective_message, "User ID harus berupa angka."
        )
        return

    repo.set_user_mode(target_id, "bot")
    await response_service.send_reply(
        update.effective_message,
        f"Auto-reply untuk user <code>{target_id}</code> diaktifkan kembali (mode: <b>bot</b>).",
    )
