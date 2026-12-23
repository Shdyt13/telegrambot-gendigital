"""Handlers for incoming messages: admin reply bridge, intake steps, handoff, rules, and media."""

from __future__ import annotations

from datetime import datetime, timezone

from telegram import Update
from telegram.constants import ParseMode
from telegram.error import TelegramError
from telegram.ext import ContextTypes

from app.database.models import DatabaseRepository
from app.handlers.menu import (
    build_quick_action_keyboard,
    get_settings_from_context,
    handle_intake_text_step,
    is_admin_user,
    resolve_admin_notify_targets,
    send_admin_notification,
)
from app.services.message_processor import MessageProcessor, should_suppress_fallback
from app.services.response_service import (
    RATE_LIMIT_REPLY,
    ResponseService,
    escape_html,
)
from app.utils.logger import get_logger
from app.utils.rate_limiter import RateLimiter
from app.utils.time_utils import is_within_business_hours

logger = get_logger(__name__)


def _get_services(
    context: ContextTypes.DEFAULT_TYPE,
) -> tuple[
    ResponseService,
    MessageProcessor,
    DatabaseRepository | None,
    RateLimiter | None,
]:
    """Retrieve shared services, optional DB repository, and optional rate limiter."""
    bot_data = getattr(context, "bot_data", None)
    repository: DatabaseRepository | None = None
    rate_limiter: RateLimiter | None = None

    if isinstance(bot_data, dict):
        maybe_repo = bot_data.get("db_repository")
        if isinstance(maybe_repo, DatabaseRepository):
            repository = maybe_repo

        maybe_limiter = bot_data.get("rate_limiter")
        if isinstance(maybe_limiter, RateLimiter):
            rate_limiter = maybe_limiter

        response_service = bot_data.get("response_service")
        processor = bot_data.get("message_processor")
        if isinstance(response_service, ResponseService) and isinstance(
            processor, MessageProcessor
        ):
            return response_service, processor, repository, rate_limiter

    response_service = ResponseService()
    processor = MessageProcessor(response_service=response_service)
    return response_service, processor, repository, rate_limiter


def _persist_interaction(
    repository: DatabaseRepository | None,
    update: Update,
    incoming_message: str,
    outgoing_message: str,
    status: str,
) -> None:
    """Safely record user profile and conversation exchange to SQLite."""
    if repository is None:
        return

    user = update.effective_user
    if user is None:
        return

    try:
        user_rec = repository.upsert_user(
            telegram_id=user.id,
            username=getattr(user, "username", None),
            first_name=getattr(user, "first_name", None),
            last_name=getattr(user, "last_name", None),
        )
        repository.log_conversation(
            user_id=user_rec.id,
            incoming_message=incoming_message,
            outgoing_message=outgoing_message,
            status=status,
        )
    except Exception as exc:
        logger.error("Gagal mencatat percakapan ke database: %s", exc)


def _detect_attachment_kind(message: object) -> tuple[str, str]:
    """Identify the type of non-text attachment and extract any caption."""
    caption = (getattr(message, "caption", None) or "").strip()
    if getattr(message, "photo", None):
        return "foto", caption
    if getattr(message, "document", None):
        doc = message.document
        file_name = getattr(doc, "file_name", None)
        kind = f"dokumen ({file_name})" if file_name else "dokumen"
        return kind, caption
    if getattr(message, "voice", None):
        return "pesan suara", caption
    if getattr(message, "audio", None):
        return "audio", caption
    if getattr(message, "video", None):
        return "video", caption
    if getattr(message, "sticker", None):
        return "stiker", caption
    return "lampiran", caption


async def _try_handle_admin_reply_bridge(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    repository: DatabaseRepository | None,
    response_service: ResponseService,
    *,
    is_text: bool = True,
) -> bool:
    """If an authorized admin replies to a bridged notification, forward reply to customer."""
    message = update.effective_message
    user = update.effective_user
    if message is None or user is None or repository is None:
        return False

    reply_to = getattr(message, "reply_to_message", None)
    if reply_to is None:
        return False

    # Strictly enforce admin authorization on reply bridge
    if not is_admin_user(user.id, context):
        return False

    chat = getattr(message, "chat", None)
    admin_chat_id = getattr(chat, "id", None) or user.id
    replied_msg_id = getattr(reply_to, "message_id", None)
    if not isinstance(replied_msg_id, int):
        return False

    bridge = repository.lookup_bridge_message(
        admin_chat_id=int(admin_chat_id),
        admin_message_id=replied_msg_id,
    )
    if bridge is None:
        return False

    bot = getattr(context, "bot", None)
    if bot is None:
        return False

    try:
        if is_text and message.text:
            customer_text = (
                "<b>Balasan dari Tim Gendigital.id:</b>\n\n"
                f"{escape_html(message.text)}"
            )
            await bot.send_message(
                chat_id=bridge.customer_user_id,
                text=customer_text,
                parse_mode=ParseMode.HTML,
            )
            summary = message.text[:120]
        else:
            copy_fn = getattr(bot, "copy_message", None)
            if callable(copy_fn) and getattr(message, "message_id", None) is not None:
                await copy_fn(
                    chat_id=bridge.customer_user_id,
                    from_chat_id=int(admin_chat_id),
                    message_id=message.message_id,
                )
            else:
                await bot.send_message(
                    chat_id=bridge.customer_user_id,
                    text="<b>Balasan lampiran dari Tim Gendigital.id.</b>",
                    parse_mode=ParseMode.HTML,
                )
            summary = "[lampiran]"

        repository.set_user_mode(bridge.customer_user_id, "human_active")
        if bridge.ticket_code:
            repository.update_ticket_status(bridge.ticket_code, "replied")

        ticket_info = (
            f" (tiket <code>{escape_html(bridge.ticket_code)}</code> → <b>replied</b>)"
            if bridge.ticket_code
            else ""
        )
        await response_service.send_reply(
            message,
            f"Balasan diteruskan ke pelanggan{ticket_info}.\n"
            f"<i>Mode sesi pelanggan: human_active (auto-reply dijeda).</i>",
            show_typing=False,
        )
        logger.info(
            "Admin %s membalas pelanggan %s melalui reply bridge (%s)",
            user.id,
            bridge.customer_user_id,
            summary,
        )
    except TelegramError as exc:
        logger.error("Gagal meneruskan balasan admin via bridge: %s", exc)
        await response_service.send_reply(
            message,
            f"Gagal mengirim balasan ke pelanggan: <code>{escape_html(exc)}</code>",
            show_typing=False,
        )

    return True


async def _notify_incoming_to_admins(
    context: ContextTypes.DEFAULT_TYPE,
    repository: DatabaseRepository | None,
    update: Update,
    incoming_message: str,
    outgoing_message: str,
    status: str,
) -> None:
    """Send structured HTML notification to admin chat(s) when enabled."""
    bot_data = getattr(context, "bot_data", None)
    if not isinstance(bot_data, dict) or not bot_data.get(
        "notify_admin_on_message", False
    ):
        return

    user = update.effective_user
    if user is None:
        return

    sender_name = escape_html(getattr(user, "first_name", None) or "Pengguna")
    username = getattr(user, "username", None)
    sender_label = (
        f"{sender_name} (@{escape_html(username)})" if username else sender_name
    )

    latest_ticket = (
        repository.get_latest_ticket_for_user(user.id)
        if repository is not None
        else None
    )
    ticket_code = latest_ticket.ticket_code if latest_ticket else None

    reply_preview = (
        escape_html(outgoing_message[:260])
        if outgoing_message
        else "<i>(tidak dibalas otomatis)</i>"
    )
    notification = (
        "<b>Pesan Masuk Baru</b>\n\n"
        f"• <b>Pengirim:</b> {sender_label}\n"
        f"• <b>User ID:</b> <code>{user.id}</code>\n"
        f"• <b>Status:</b> <code>{escape_html(status)}</code>\n"
        f"• <b>Pesan:</b> {escape_html(incoming_message[:400])}\n"
        f"• <b>Respons Bot:</b> {reply_preview}\n\n"
        "<i>Balas (Reply) pesan ini untuk langsung membalas pelanggan.</i>"
    )

    await send_admin_notification(
        context,
        customer_user_id=user.id,
        text=notification,
        ticket_code=ticket_code,
        include_action_buttons=True,
    )


async def handle_text_message(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
) -> None:
    """Receive a text message, handle bridge/intake/handoff/rules, and send a reply."""
    message = update.effective_message
    user = update.effective_user
    user_id = user.id if user else None
    incoming_text = message.text if message else None

    response_service, processor, repository, rate_limiter = _get_services(context)

    # 1. Admin Reply Bridge takes highest priority
    if await _try_handle_admin_reply_bridge(
        update, context, repository, response_service, is_text=True
    ):
        return

    # 2. Rate limiting (skip for admins)
    if (
        rate_limiter is not None
        and user_id is not None
        and not is_admin_user(user_id, context)
    ):
        if not rate_limiter.is_allowed(user_id):
            logger.warning("Rate limit terlampaui untuk user_id=%s", user_id)
            await response_service.send_reply(message, RATE_LIMIT_REPLY)
            return

    # 3. Check user session state (guided intake or human handoff)
    session = (
        repository.get_or_create_session(user_id)
        if repository is not None and user_id is not None
        else None
    )

    if session is not None and session.current_step != "idle" and incoming_text:
        consumed = await handle_intake_text_step(update, context, session, incoming_text)
        if consumed:
            return

    if session is not None and session.mode == "human_active":
        logger.info("Pesan dari user_id=%s diteruskan ke tim (mode=human_active)", user_id)
        _persist_interaction(
            repository=repository,
            update=update,
            incoming_message=incoming_text or "",
            outgoing_message="",
            status="human_active_forwarded",
        )
        await _notify_incoming_to_admins(
            context=context,
            repository=repository,
            update=update,
            incoming_message=incoming_text or "",
            outgoing_message="",
            status="human_active_forwarded",
        )
        return

    # 4. Compute fallback cooldown & business hours
    settings = get_settings_from_context(context)
    cooldown_sec = settings.fallback_cooldown_seconds if settings else 90
    start_h = settings.business_hours_start if settings else "08:00"
    end_h = settings.business_hours_end if settings else "20:00"
    tz_name = settings.timezone if settings else "Asia/Jakarta"

    suppress_fallback = (
        should_suppress_fallback(session.last_fallback_at, cooldown_sec)
        if session is not None
        else False
    )

    result = await processor.process_text_async(
        incoming_text, suppress_fallback=suppress_fallback
    )

    reply_text = result.reply_text
    if (
        result.should_reply
        and result.status in {"default_fallback", "ai_response"}
        and not is_within_business_hours(start_h, end_h, tz_name)
    ):
        reply_text = (
            f"{reply_text}\n\n"
            f"{response_service.build_after_hours_note(start_h, end_h)}"
        )

    if (
        result.status == "default_fallback"
        and repository is not None
        and user_id is not None
    ):
        repository.update_session(
            user_id,
            last_fallback_at=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S%z"),
        )

    logger.info(
        "Pesan teks dari user_id=%s diproses (status=%s, rule=%s)",
        user_id if user_id is not None else "unknown",
        result.status,
        result.matched_rule,
    )

    _persist_interaction(
        repository=repository,
        update=update,
        incoming_message=incoming_text or "",
        outgoing_message=reply_text if result.should_reply else "",
        status=result.status,
    )

    if result.should_reply:
        reply_markup = (
            build_quick_action_keyboard()
            if result.status in {"matched_rule", "default_fallback", "ai_response"}
            else None
        )
        await response_service.send_reply(
            message,
            reply_text,
            reply_markup=reply_markup,
        )

    await _notify_incoming_to_admins(
        context=context,
        repository=repository,
        update=update,
        incoming_message=incoming_text or "",
        outgoing_message=reply_text if result.should_reply else "",
        status=result.status,
    )


async def handle_unsupported_message(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
) -> None:
    """Handle non-text attachments politely (photo, document, voice, sticker, etc.)."""
    message = update.effective_message
    user = update.effective_user
    user_id = user.id if user else None

    response_service, _, repository, _ = _get_services(context)

    # Allow admins to reply with media via Reply Bridge
    if await _try_handle_admin_reply_bridge(
        update, context, repository, response_service, is_text=False
    ):
        return

    kind, caption = _detect_attachment_kind(message)
    logger.info("Lampiran non-teks (%s) diterima dari user_id=%s", kind, user_id or "unknown")

    session = (
        repository.get_or_create_session(user_id)
        if repository is not None and user_id is not None
        else None
    )
    is_human_active = session is not None and session.mode == "human_active"

    settings = get_settings_from_context(context)
    start_h = settings.business_hours_start if settings else "08:00"
    end_h = settings.business_hours_end if settings else "20:00"
    tz_name = settings.timezone if settings else "Asia/Jakarta"
    is_open = is_within_business_hours(start_h, end_h, tz_name)

    reply_text = response_service.build_attachment_ack_message(
        kind,
        is_human_active=is_human_active,
        is_open=is_open,
        business_hours_start=start_h,
        business_hours_end=end_h,
    )
    incoming_log = f"[{kind}] {caption}".strip() if caption else f"[{kind}]"

    _persist_interaction(
        repository=repository,
        update=update,
        incoming_message=incoming_log,
        outgoing_message=reply_text,
        status="attachment_received",
    )

    await response_service.send_reply(
        message,
        reply_text,
        reply_markup=None if is_human_active else build_quick_action_keyboard(),
    )

    # Copy media to admin(s) if possible, plus structured notification card
    bot = getattr(context, "bot", None)
    bot_data = getattr(context, "bot_data", None)
    if (
        isinstance(bot_data, dict)
        and bot_data.get("notify_admin_on_message", False)
        and bot is not None
        and user_id is not None
        and message is not None
    ):
        copy_fn = getattr(bot, "copy_message", None)
        chat_id = getattr(getattr(message, "chat", None), "id", None)
        msg_id = getattr(message, "message_id", None)
        if callable(copy_fn) and chat_id is not None and msg_id is not None:
            for target_id in resolve_admin_notify_targets(
                context, repository, exclude_user_id=user_id
            ):
                try:
                    await copy_fn(
                        chat_id=target_id,
                        from_chat_id=chat_id,
                        message_id=msg_id,
                    )
                except TelegramError:
                    pass

    await _notify_incoming_to_admins(
        context=context,
        repository=repository,
        update=update,
        incoming_message=incoming_log,
        outgoing_message=reply_text,
        status="attachment_received",
    )
