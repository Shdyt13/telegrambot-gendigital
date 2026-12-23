"""Interactive Inline Keyboard menus, 4-step consultation intake, and admin action callbacks."""

from __future__ import annotations

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.constants import ParseMode
from telegram.error import TelegramError
from telegram.ext import ContextTypes

from app.config.settings import Settings
from app.database.models import (
    ConsultationTicketRecord,
    DatabaseRepository,
    UserSessionRecord,
)
from app.services.response_service import ResponseService, escape_html
from app.utils.logger import get_logger
from app.utils.time_utils import is_within_business_hours

logger = get_logger(__name__)

SEGMENT_LABELS: dict[str, str] = {
    "umkm": "Pelaku Usaha / UMKM",
    "instansi": "Instansi / Swasta",
    "mahasiswa": "Mahasiswa / Riset",
    "umum": "Komunitas / Umum",
}

SERVICE_LABELS: dict[str, str] = {
    "web": "Web App / Website / PWA",
    "ai": "AI / Computer Vision / OCR",
    "auto": "Otomasi Sistem (WA/PDF/Docker)",
    "diskusi": "Diskusi Konsep Dulu",
}


# ------------------------------------------------------------------
# Inline Keyboard Builders
# ------------------------------------------------------------------


def build_main_menu_keyboard() -> InlineKeyboardMarkup:
    """Primary Gendigital.id Inline Keyboard menu."""
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton(
                    "Mulai Konsultasi Gratis", callback_data="intake:start"
                )
            ],
            [
                InlineKeyboardButton("Layanan Kami", callback_data="menu:services"),
                InlineKeyboardButton("Portofolio Proyek", callback_data="menu:portfolio"),
            ],
            [
                InlineKeyboardButton("Promo Aktif", callback_data="menu:promo"),
                InlineKeyboardButton("FAQ & Cara Kerja", callback_data="menu:faq"),
            ],
            [
                InlineKeyboardButton("Bicara dengan Tim", callback_data="menu:handoff")
            ],
        ]
    )


def build_submenu_keyboard(*, include_consult: bool = True) -> InlineKeyboardMarkup:
    """Submenu keyboard with optional consult CTA and clean back-to-main button."""
    rows: list[list[InlineKeyboardButton]] = []
    if include_consult:
        rows.append(
            [
                InlineKeyboardButton(
                    "Mulai Konsultasi Gratis", callback_data="intake:start"
                )
            ]
        )
    rows.append([InlineKeyboardButton("← Menu Utama", callback_data="menu:main")])
    return InlineKeyboardMarkup(rows)


def build_quick_action_keyboard() -> InlineKeyboardMarkup:
    """Compact action keyboard attached to keyword replies and fallbacks."""
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton(
                    "Mulai Konsultasi Gratis", callback_data="intake:start"
                ),
                InlineKeyboardButton("Bicara dengan Tim", callback_data="menu:handoff"),
            ],
            [InlineKeyboardButton("← Menu Utama", callback_data="menu:main")],
        ]
    )


def build_intake_segment_keyboard() -> InlineKeyboardMarkup:
    """Step 1: Choose user segment (universal audiences)."""
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton(
                    "Pelaku Usaha / UMKM", callback_data="intake:seg:umkm"
                ),
                InlineKeyboardButton(
                    "Instansi / Swasta", callback_data="intake:seg:instansi"
                ),
            ],
            [
                InlineKeyboardButton(
                    "Mahasiswa / Riset", callback_data="intake:seg:mahasiswa"
                ),
                InlineKeyboardButton(
                    "Komunitas / Umum", callback_data="intake:seg:umum"
                ),
            ],
            [InlineKeyboardButton("Batalkan", callback_data="intake:cancel")],
        ]
    )


def build_intake_service_keyboard() -> InlineKeyboardMarkup:
    """Step 2: Choose service type."""
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton(
                    "Web App / Website / PWA", callback_data="intake:svc:web"
                )
            ],
            [
                InlineKeyboardButton(
                    "AI / Computer Vision / OCR", callback_data="intake:svc:ai"
                )
            ],
            [
                InlineKeyboardButton(
                    "Otomasi Sistem (WA/PDF/Docker)", callback_data="intake:svc:auto"
                )
            ],
            [
                InlineKeyboardButton(
                    "Diskusi Konsep Dulu", callback_data="intake:svc:diskusi"
                )
            ],
            [InlineKeyboardButton("Batalkan", callback_data="intake:cancel")],
        ]
    )


def build_intake_cancel_keyboard() -> InlineKeyboardMarkup:
    """Step 3: Cancel button while typing project brief."""
    return InlineKeyboardMarkup(
        [[InlineKeyboardButton("Batalkan", callback_data="intake:cancel")]]
    )


def build_intake_contact_keyboard() -> InlineKeyboardMarkup:
    """Step 4: Use Telegram account directly or type optional email/WhatsApp."""
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton(
                    "Gunakan Akun Telegram Ini",
                    callback_data="intake:contact:telegram",
                )
            ],
            [InlineKeyboardButton("Batalkan", callback_data="intake:cancel")],
        ]
    )


def build_admin_notification_keyboard(
    customer_user_id: int,
    ticket_code: str | None = None,
) -> InlineKeyboardMarkup:
    """Action buttons on admin notification cards."""
    code_token = ticket_code or "NONE"
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton(
                    "Tandai Ditangani",
                    callback_data=f"adm:review:{customer_user_id}:{code_token}",
                ),
                InlineKeyboardButton(
                    "Tutup & Aktifkan Bot",
                    callback_data=f"adm:close:{customer_user_id}:{code_token}",
                ),
            ]
        ]
    )


# ------------------------------------------------------------------
# Shared Context & Notification Helpers
# ------------------------------------------------------------------


def get_settings_from_context(context: ContextTypes.DEFAULT_TYPE) -> Settings | None:
    bot_data = getattr(context, "bot_data", None)
    if isinstance(bot_data, dict):
        maybe = bot_data.get("settings")
        if isinstance(maybe, Settings):
            return maybe
    return None


def get_repository_from_context(
    context: ContextTypes.DEFAULT_TYPE,
) -> DatabaseRepository | None:
    bot_data = getattr(context, "bot_data", None)
    if isinstance(bot_data, dict):
        maybe = bot_data.get("db_repository")
        if isinstance(maybe, DatabaseRepository):
            return maybe
    return None


def get_response_service_from_context(
    context: ContextTypes.DEFAULT_TYPE,
) -> ResponseService:
    bot_data = getattr(context, "bot_data", None)
    if isinstance(bot_data, dict):
        maybe = bot_data.get("response_service")
        if isinstance(maybe, ResponseService):
            return maybe
    return ResponseService()


def is_admin_user(user_id: int | None, context: ContextTypes.DEFAULT_TYPE) -> bool:
    """Check whether Telegram user_id is an authorized administrator."""
    if user_id is None:
        return False

    bot_data = getattr(context, "bot_data", None)
    if not isinstance(bot_data, dict):
        return False

    repo = bot_data.get("db_repository")
    if isinstance(repo, DatabaseRepository) and repo.is_admin(user_id):
        return True

    admin_ids = bot_data.get("admin_ids")
    if isinstance(admin_ids, (tuple, list, set)) and user_id in admin_ids:
        return True

    return False


def resolve_admin_notify_targets(
    context: ContextTypes.DEFAULT_TYPE,
    repository: DatabaseRepository | None,
    *,
    exclude_user_id: int | None = None,
) -> list[int]:
    """Return target chat IDs for admin notifications (group ID if set, else admin IDs)."""
    settings = get_settings_from_context(context)
    if settings is not None and settings.admin_notify_group_id is not None:
        return [settings.admin_notify_group_id]

    admin_ids: set[int] = set()
    bot_data = getattr(context, "bot_data", None)
    if isinstance(bot_data, dict):
        configured = bot_data.get("admin_ids")
        if isinstance(configured, (tuple, list, set)):
            admin_ids.update(int(aid) for aid in configured)

    if repository is not None:
        try:
            for admin in repository.list_admins():
                admin_ids.add(admin.telegram_id)
        except Exception as exc:
            logger.error("Gagal membaca daftar admin: %s", exc)

    if exclude_user_id is not None:
        admin_ids.discard(exclude_user_id)

    return sorted(admin_ids)


async def send_admin_notification(
    context: ContextTypes.DEFAULT_TYPE,
    *,
    customer_user_id: int,
    text: str,
    ticket_code: str | None = None,
    include_action_buttons: bool = True,
) -> int:
    """Send an HTML notification to admin chat(s) and persist reply-bridge mappings."""
    bot = getattr(context, "bot", None)
    if bot is None:
        return 0

    repo = get_repository_from_context(context)
    targets = resolve_admin_notify_targets(
        context, repo, exclude_user_id=customer_user_id
    )
    if not targets:
        return 0

    reply_markup = (
        build_admin_notification_keyboard(customer_user_id, ticket_code)
        if include_action_buttons
        else None
    )

    sent_count = 0
    for target_chat_id in targets:
        try:
            sent_msg = await bot.send_message(
                chat_id=target_chat_id,
                text=text,
                parse_mode=ParseMode.HTML,
                reply_markup=reply_markup,
            )
            sent_count += 1
            msg_id = getattr(sent_msg, "message_id", None)
            if repo is not None and isinstance(msg_id, int):
                repo.save_bridge_message(
                    admin_chat_id=target_chat_id,
                    admin_message_id=msg_id,
                    customer_user_id=customer_user_id,
                    ticket_code=ticket_code,
                )
        except TelegramError as exc:
            logger.warning(
                "Gagal mengirim notifikasi ke admin chat_id=%s: %s",
                target_chat_id,
                exc,
            )

    return sent_count


def _business_hours_params(context: ContextTypes.DEFAULT_TYPE) -> tuple[str, str, str, bool]:
    settings = get_settings_from_context(context)
    start = settings.business_hours_start if settings else "08:00"
    end = settings.business_hours_end if settings else "20:00"
    tz_name = settings.timezone if settings else "Asia/Jakarta"
    is_open = is_within_business_hours(start, end, tz_name)
    return start, end, tz_name, is_open


# ------------------------------------------------------------------
# Ticket Finalization Helper (Step 4 completion)
# ------------------------------------------------------------------


async def finalize_consultation_ticket(
    *,
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    contact_info: str,
    via_callback: bool = False,
) -> ConsultationTicketRecord | None:
    """Create the consultation ticket, notify customer and admins, and reset intake state."""
    user = update.effective_user
    repo = get_repository_from_context(context)
    response_service = get_response_service_from_context(context)
    if user is None or repo is None:
        return None

    session = repo.get_or_create_session(user.id)
    draft = dict(session.draft_payload)
    segment = str(draft.get("segment") or "Umum")
    service_type = str(draft.get("service_type") or "Diskusi Konsep Dulu")
    brief = str(draft.get("brief") or "-")

    full_name_parts = [
        getattr(user, "first_name", None) or "",
        getattr(user, "last_name", None) or "",
    ]
    full_name = " ".join(p for p in full_name_parts if p).strip() or "Pengguna"
    username = getattr(user, "username", None)

    user_rec = repo.upsert_user(
        telegram_id=user.id,
        username=username,
        first_name=getattr(user, "first_name", None),
        last_name=getattr(user, "last_name", None),
    )

    ticket = repo.create_ticket(
        user_id=user.id,
        username=username,
        full_name=full_name,
        segment=segment,
        service_type=service_type,
        brief=brief,
        contact_info=contact_info,
    )
    repo.reset_intake_step(user.id)

    start_h, end_h, tz_name, is_open = _business_hours_params(context)
    confirm_text = response_service.build_ticket_confirmation_message(
        ticket,
        is_open=is_open,
        business_hours_start=start_h,
        business_hours_end=end_h,
    )
    repo.log_conversation(
        user_id=user_rec.id,
        incoming_message=f"[Tiket Konsultasi {ticket.ticket_code}] {brief}",
        outgoing_message=confirm_text,
        status="ticket_created",
    )

    if via_callback and update.callback_query is not None:
        await response_service.edit_or_send(
            update.callback_query,
            confirm_text,
            reply_markup=build_submenu_keyboard(include_consult=False),
        )
    else:
        await response_service.send_reply(
            update.effective_message,
            confirm_text,
            reply_markup=build_submenu_keyboard(include_consult=False),
        )

    admin_card = response_service.build_admin_ticket_card(ticket, tz_name=tz_name)
    await send_admin_notification(
        context,
        customer_user_id=user.id,
        text=admin_card,
        ticket_code=ticket.ticket_code,
        include_action_buttons=True,
    )
    return ticket


async def handle_intake_text_step(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    session: UserSessionRecord,
    text: str,
) -> bool:
    """Process user text during guided intake steps (ask_brief / ask_contact).

    Returns True if the message was consumed by the intake flow.
    """
    user = update.effective_user
    repo = get_repository_from_context(context)
    response_service = get_response_service_from_context(context)
    if user is None or repo is None:
        return False

    cleaned = text.strip()
    if session.current_step == "ask_brief":
        if len(cleaned) < 5:
            await response_service.send_reply(
                update.effective_message,
                "Mohon tuliskan ringkasan kebutuhan atau kendala Anda minimal beberapa kata "
                "agar tim kami dapat memahami konteksnya dengan baik.",
                reply_markup=build_intake_cancel_keyboard(),
            )
            return True

        draft = dict(session.draft_payload)
        draft["brief"] = cleaned[:1000]
        repo.update_session(
            user.id,
            current_step="ask_contact",
            draft_payload=draft,
        )
        await response_service.send_reply(
            update.effective_message,
            "<b>Langkah 4 dari 4 — Kontak Lanjutan</b>\n\n"
            "Terima kasih! Anda dapat menekan tombol <b>Gunakan Akun Telegram Ini</b> "
            "di bawah, atau langsung ketikkan nomor WhatsApp / email opsional yang "
            "bisa kami hubungi.",
            reply_markup=build_intake_contact_keyboard(),
        )
        return True

    if session.current_step == "ask_contact":
        await finalize_consultation_ticket(
            update=update,
            context=context,
            contact_info=cleaned[:200],
            via_callback=False,
        )
        return True

    if session.current_step in {"ask_segment", "ask_service"}:
        prompt = (
            "Silakan pilih salah satu tombol di atas untuk melanjutkan formulir konsultasi, "
            "atau ketik /batal untuk membatalkan."
        )
        kb = (
            build_intake_segment_keyboard()
            if session.current_step == "ask_segment"
            else build_intake_service_keyboard()
        )
        await response_service.send_reply(
            update.effective_message, prompt, reply_markup=kb
        )
        return True

    return False


# ------------------------------------------------------------------
# Public Commands: /menu, /batal, /hapusdata
# ------------------------------------------------------------------


async def menu_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Open the main interactive menu and return session to bot mode (/menu)."""
    user = update.effective_user
    repo = get_repository_from_context(context)
    settings = get_settings_from_context(context)
    response_service = get_response_service_from_context(context)

    if user is not None and repo is not None:
        repo.update_session(
            user.id,
            mode="bot",
            current_step="idle",
            draft_payload={},
        )

    text = response_service.build_start_message(
        first_name=user.first_name if user else None,
        brand_name=settings.brand_name if settings else "Gendigital.id",
        website_url=(
            settings.website_url
            if settings
            else "https://gendigital-web.gendigital-id.workers.dev/"
        ),
    )
    await response_service.send_reply(
        update.effective_message,
        text,
        reply_markup=build_main_menu_keyboard(),
    )


async def cancel_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Cancel an in-progress consultation form (/batal)."""
    user = update.effective_user
    repo = get_repository_from_context(context)
    response_service = get_response_service_from_context(context)

    was_active = False
    if user is not None and repo is not None:
        session = repo.get_or_create_session(user.id)
        was_active = session.current_step != "idle"
        repo.reset_intake_step(user.id)

    if was_active:
        msg = (
            "Pengisian formulir konsultasi dibatalkan.\n\n"
            "Anda dapat memulai kembali kapan saja melalui tombol di bawah atau /menu."
        )
    else:
        msg = (
            "Tidak ada formulir yang sedang berlangsung.\n\n"
            "Gunakan menu di bawah ini jika ada yang bisa kami bantu."
        )

    await response_service.send_reply(
        update.effective_message,
        msg,
        reply_markup=build_main_menu_keyboard(),
    )


async def delete_data_command(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    """Handle /hapusdata privacy request and notify administrators."""
    user = update.effective_user
    settings = get_settings_from_context(context)
    response_service = get_response_service_from_context(context)
    contact_url = (
        settings.contact_telegram_url if settings else "https://t.me/gendigital_id"
    )

    reply_text = response_service.build_data_deletion_message(
        contact_telegram_url=contact_url
    )
    await response_service.send_reply(
        update.effective_message,
        reply_text,
        reply_markup=build_submenu_keyboard(include_consult=False),
    )

    if user is not None:
        sender = escape_html(user.first_name or "Pengguna")
        if getattr(user, "username", None):
            sender = f"{sender} (@{escape_html(user.username)})"
        notif = (
            "<b>Permintaan Penghapusan Data (/hapusdata)</b>\n\n"
            f"• <b>Pengirim:</b> {sender}\n"
            f"• <b>User ID:</b> <code>{user.id}</code>\n\n"
            "Mohon tindak lanjuti sesuai Kebijakan Privasi Gendigital.id."
        )
        await send_admin_notification(
            context,
            customer_user_id=user.id,
            text=notif,
            include_action_buttons=False,
        )


# ------------------------------------------------------------------
# CallbackQueryHandler Router (menu:*, intake:*, adm:*)
# ------------------------------------------------------------------


async def handle_callback_query(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    """Route all Inline Keyboard button callbacks cleanly."""
    query = update.callback_query
    if query is None:
        return

    await query.answer()

    data = (query.data or "").strip()
    user = update.effective_user
    repo = get_repository_from_context(context)
    settings = get_settings_from_context(context)
    response_service = get_response_service_from_context(context)
    start_h, end_h, _, is_open = _business_hours_params(context)

    brand_name = settings.brand_name if settings else "Gendigital.id"
    website_url = (
        settings.website_url
        if settings
        else "https://gendigital-web.gendigital-id.workers.dev/"
    )
    contact_url = (
        settings.contact_telegram_url if settings else "https://t.me/gendigital_id"
    )

    # --- Navigation menus ---
    if data == "menu:main":
        if user is not None and repo is not None:
            repo.update_session(
                user.id, mode="bot", current_step="idle", draft_payload={}
            )
        text = response_service.build_start_message(
            first_name=user.first_name if user else None,
            brand_name=brand_name,
            website_url=website_url,
        )
        await response_service.edit_or_send(
            query, text, reply_markup=build_main_menu_keyboard()
        )
        return

    if data == "menu:services":
        text = response_service.build_services_message(
            brand_name=brand_name, website_url=website_url
        )
        await response_service.edit_or_send(
            query, text, reply_markup=build_submenu_keyboard(include_consult=True)
        )
        return

    if data == "menu:portfolio":
        text = response_service.build_portfolio_message()
        await response_service.edit_or_send(
            query, text, reply_markup=build_submenu_keyboard(include_consult=True)
        )
        return

    if data == "menu:promo":
        text = response_service.build_promo_message()
        await response_service.edit_or_send(
            query, text, reply_markup=build_submenu_keyboard(include_consult=True)
        )
        return

    if data == "menu:faq":
        text = response_service.build_faq_message(
            business_hours_start=start_h,
            business_hours_end=end_h,
            contact_telegram_url=contact_url,
        )
        await response_service.edit_or_send(
            query, text, reply_markup=build_submenu_keyboard(include_consult=True)
        )
        return

    if data == "menu:handoff":
        if user is not None and repo is not None:
            repo.update_session(
                user.id, mode="human_active", current_step="idle", draft_payload={}
            )
            sender = escape_html(user.first_name or "Pengguna")
            if getattr(user, "username", None):
                sender = f"{sender} (@{escape_html(user.username)})"
            notif = (
                "<b>Permintaan Bicara dengan Tim</b>\n\n"
                f"• <b>Pengirim:</b> {sender}\n"
                f"• <b>User ID:</b> <code>{user.id}</code>\n"
                "• <b>Mode Sesi:</b> <code>human_active</code> (auto-reply dijeda)\n\n"
                "<i>Balas (Reply) pesan ini untuk langsung membalas pelanggan.</i>"
            )
            await send_admin_notification(
                context,
                customer_user_id=user.id,
                text=notif,
                include_action_buttons=True,
            )

        text = response_service.build_human_handoff_message(
            is_open=is_open,
            business_hours_start=start_h,
            business_hours_end=end_h,
            contact_telegram_url=contact_url,
        )
        await response_service.edit_or_send(
            query, text, reply_markup=build_submenu_keyboard(include_consult=False)
        )
        return

    # --- Guided 4-Step Consultation Intake ---
    if data == "intake:start":
        if user is not None and repo is not None:
            repo.update_session(
                user.id,
                mode="bot",
                current_step="ask_segment",
                draft_payload={},
            )
        await response_service.edit_or_send(
            query,
            "<b>Langkah 1 dari 4 — Pilih Kalangan Anda</b>\n\n"
            "Agar diskusi lebih tepat sasaran, kebutuhan Anda berasal dari kalangan mana?",
            reply_markup=build_intake_segment_keyboard(),
        )
        return

    if data.startswith("intake:seg:"):
        seg_key = data.split(":", maxsplit=2)[2]
        segment_label = SEGMENT_LABELS.get(seg_key, "Komunitas / Umum")
        if user is not None and repo is not None:
            session = repo.get_or_create_session(user.id)
            draft = dict(session.draft_payload)
            draft["segment"] = segment_label
            repo.update_session(
                user.id, current_step="ask_service", draft_payload=draft
            )
        await response_service.edit_or_send(
            query,
            "<b>Langkah 2 dari 4 — Pilih Kebutuhan Utama</b>\n\n"
            f"Kalangan dipilih: <b>{escape_html(segment_label)}</b>\n\n"
            "Solusi apa yang sedang Anda rencanakan atau butuhkan?",
            reply_markup=build_intake_service_keyboard(),
        )
        return

    if data.startswith("intake:svc:"):
        svc_key = data.split(":", maxsplit=2)[2]
        service_label = SERVICE_LABELS.get(svc_key, "Diskusi Konsep Dulu")
        if user is not None and repo is not None:
            session = repo.get_or_create_session(user.id)
            draft = dict(session.draft_payload)
            draft["service_type"] = service_label
            repo.update_session(
                user.id, current_step="ask_brief", draft_payload=draft
            )
        await response_service.edit_or_send(
            query,
            "<b>Langkah 3 dari 4 — Ceritakan Ringkasan Kebutuhan</b>\n\n"
            f"Kebutuhan dipilih: <b>{escape_html(service_label)}</b>\n\n"
            "Silakan tuliskan ringkasan ide, tujuan, atau kendala sistem Anda "
            "dalam <b>satu pesan teks</b> di chat ini.",
            reply_markup=build_intake_cancel_keyboard(),
        )
        return

    if data == "intake:contact:telegram":
        username = getattr(user, "username", None) if user else None
        contact_info = f"Telegram (@{username})" if username else "Akun Telegram ini"
        await finalize_consultation_ticket(
            update=update,
            context=context,
            contact_info=contact_info,
            via_callback=True,
        )
        return

    if data == "intake:cancel":
        if user is not None and repo is not None:
            repo.reset_intake_step(user.id)
        await response_service.edit_or_send(
            query,
            "Pengisian formulir konsultasi dibatalkan.\n\n"
            "Silakan pilih menu di bawah ini jika ada hal lain yang ingin Anda lihat.",
            reply_markup=build_main_menu_keyboard(),
        )
        return

    # --- Admin Action Buttons on Notification Cards ---
    if data.startswith("adm:"):
        if not is_admin_user(user.id if user else None, context):
            await query.answer("Akses ditolak. Khusus administrator.", show_alert=True)
            return

        parts = data.split(":")
        if len(parts) < 4:
            return
        action, customer_id_str, code_token = parts[1], parts[2], parts[3]
        try:
            customer_id = int(customer_id_str)
        except ValueError:
            return
        ticket_code = None if code_token == "NONE" else code_token

        if repo is None:
            return

        if action == "review":
            repo.set_user_mode(customer_id, "human_active")
            if ticket_code:
                repo.update_ticket_status(ticket_code, "in_review")
            status_note = (
                f"\n\n<i>Status diperbarui: Ditangani oleh tim "
                f"(mode: human_active{f', tiket {escape_html(ticket_code)}: in_review' if ticket_code else ''}).</i>"
            )
            original_text = getattr(query.message, "text_html", None) or escape_html(
                getattr(query.message, "text", "")
            )
            await response_service.edit_or_send(
                query,
                original_text + status_note,
                reply_markup=build_admin_notification_keyboard(customer_id, ticket_code),
            )
            return

        if action == "close":
            repo.set_user_mode(customer_id, "bot")
            if ticket_code:
                repo.update_ticket_status(ticket_code, "closed")
            status_note = (
                f"\n\n<i>Sesi ditutup &amp; auto-reply bot diaktifkan kembali "
                f"({f'tiket {escape_html(ticket_code)}: closed' if ticket_code else f'user {customer_id}: bot'}).</i>"
            )
            original_text = getattr(query.message, "text_html", None) or escape_html(
                getattr(query.message, "text", "")
            )
            await response_service.edit_or_send(
                query,
                original_text + status_note,
                reply_markup=None,
            )
            return
