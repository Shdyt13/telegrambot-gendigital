"""Handler for the /start command with deep-link support and Inline Keyboard (FR-002)."""

from __future__ import annotations

from telegram import Update
from telegram.ext import ContextTypes

from app.handlers.menu import (
    build_intake_segment_keyboard,
    build_main_menu_keyboard,
    build_submenu_keyboard,
    get_repository_from_context,
    get_response_service_from_context,
    get_settings_from_context,
)
from app.utils.logger import get_logger

logger = get_logger(__name__)


async def start_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Greet the user, handle optional deep-link payload, and display interactive menu."""
    user = update.effective_user
    first_name = user.first_name if user else None
    user_id = user.id if user else "unknown"

    args = list(getattr(context, "args", None) or [])
    deep_link = args[0].strip().lower() if args else ""

    logger.info("Command /start diterima dari user_id=%s (payload=%s)", user_id, deep_link or "-")

    response_service = get_response_service_from_context(context)
    repository = get_repository_from_context(context)
    settings = get_settings_from_context(context)

    brand_name = settings.brand_name if settings else "Gendigital.id"
    website_url = (
        settings.website_url
        if settings
        else "https://gendigital-web.gendigital-id.workers.dev/"
    )

    # Determine response & keyboard based on deep-link payload
    if deep_link in {"konsultasi", "consult"}:
        reply_text = (
            "<b>Langkah 1 dari 4 — Mulai Konsultasi Gratis</b>\n\n"
            "Selamat datang di <b>Gendigital.id</b>! "
            "Agar diskusi lebih tepat sasaran, kebutuhan Anda berasal dari kalangan mana?"
        )
        reply_markup = build_intake_segment_keyboard()
        initial_step = "ask_segment"
    elif deep_link == "promo_konsultasi":
        reply_text = response_service.build_promo_message()
        reply_markup = build_submenu_keyboard(include_consult=True)
        initial_step = "idle"
    elif deep_link == "proj_hpp":
        reply_text = response_service.build_portfolio_message(highlight="hpp")
        reply_markup = build_submenu_keyboard(include_consult=True)
        initial_step = "idle"
    elif deep_link == "layanan":
        reply_text = response_service.build_services_message(
            brand_name=brand_name, website_url=website_url
        )
        reply_markup = build_submenu_keyboard(include_consult=True)
        initial_step = "idle"
    else:
        reply_text = response_service.build_start_message(
            first_name=first_name,
            brand_name=brand_name,
            website_url=website_url,
        )
        reply_markup = build_main_menu_keyboard()
        initial_step = "idle"

    if repository is not None and user is not None:
        try:
            user_rec = repository.upsert_user(
                telegram_id=user.id,
                username=getattr(user, "username", None),
                first_name=user.first_name,
                last_name=getattr(user, "last_name", None),
            )
            repository.update_session(
                user.id,
                mode="bot",
                current_step=initial_step,
                draft_payload={},
                entry_source=deep_link or "direct",
            )
            repository.log_conversation(
                user_id=user_rec.id,
                incoming_message=f"/start {deep_link}".strip(),
                outgoing_message=reply_text,
                status="command_start",
            )
        except Exception as exc:
            logger.error("Gagal mencatat interaksi /start ke database: %s", exc)

    await response_service.send_reply(
        update.effective_message,
        reply_text,
        reply_markup=reply_markup,
    )
