"""Handler for the /help command (FR-003)."""

from __future__ import annotations

from telegram import Update
from telegram.ext import ContextTypes

from app.handlers.menu import (
    build_main_menu_keyboard,
    get_response_service_from_context,
    get_settings_from_context,
)
from app.utils.logger import get_logger

logger = get_logger(__name__)


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Display available commands and usage instructions."""
    user = update.effective_user
    user_id = user.id if user else "unknown"

    logger.info("Command /help diterima dari user_id=%s", user_id)

    response_service = get_response_service_from_context(context)
    settings = get_settings_from_context(context)
    reply_text = response_service.build_help_message(
        brand_name=settings.brand_name if settings else "Gendigital.id",
        business_hours_start=settings.business_hours_start if settings else "08:00",
        business_hours_end=settings.business_hours_end if settings else "20:00",
    )
    await response_service.send_reply(
        update.effective_message,
        reply_text,
        reply_markup=build_main_menu_keyboard(),
    )
