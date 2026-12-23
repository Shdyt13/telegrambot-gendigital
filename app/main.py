"""Main entrypoint for Telegram Auto Reply Bot (Gendigital.id)."""

from __future__ import annotations

import sys
from datetime import datetime, timezone

from telegram import Update
from telegram.error import InvalidToken, NetworkError, TelegramError
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

from app.config.settings import ConfigurationError, Settings, load_settings
from app.database import DatabaseConnection, DatabaseRepository
from app.handlers import (
    about_command,
    addrule_command,
    admin_command,
    cancel_command,
    delete_data_command,
    delrule_command,
    errors_command,
    handle_callback_query,
    handle_text_message,
    handle_unsupported_message,
    help_command,
    inbox_command,
    leads_command,
    menu_command,
    pause_command,
    reply_command,
    resume_command,
    rules_command,
    start_command,
    stats_command,
    status_command,
    togglerule_command,
)
from app.services import (
    DEFAULT_RULES_PATH,
    AIService,
    AutoReplyEngine,
    MessageProcessor,
    ResponseService,
)
from app.utils import ErrorMonitor, RateLimiter, get_logger, setup_logging

logger = get_logger(__name__)


async def error_handler(
    update: object,
    context: ContextTypes.DEFAULT_TYPE,
) -> None:
    """Global error handler for unexpected Telegram or runtime exceptions."""
    bot_data = getattr(context, "bot_data", None)
    if isinstance(bot_data, dict):
        monitor = bot_data.get("error_monitor")
        if isinstance(monitor, ErrorMonitor) and context.error is not None:
            monitor.record(context.error)

    logger.error(
        "Terjadi kesalahan saat memproses update: %s",
        context.error,
        exc_info=context.error,
    )


def build_application(settings: Settings) -> Application:
    """Build and configure the Telegram Bot Application instance."""
    application = Application.builder().token(settings.bot_token).build()

    # Initialize SQLite database (idempotent), seed default rules if empty, and sync admins
    db_connection = DatabaseConnection(settings.database_path)
    db_connection.initialize()
    db_repository = DatabaseRepository(db_connection)
    seeded_count = db_repository.seed_default_rules_from_json(DEFAULT_RULES_PATH)
    if seeded_count > 0:
        logger.info("Berhasil melakukan seeding %d aturan awal ke database.", seeded_count)
    if settings.admin_ids:
        db_repository.sync_admins_from_ids(settings.admin_ids)

    # Initialize shared services once at startup
    response_service = ResponseService()
    auto_reply_engine = AutoReplyEngine.from_repository(db_repository)
    ai_service = AIService.from_config(
        enabled=settings.ai_enabled,
        api_key=settings.ai_api_key,
        model=settings.ai_model,
        base_url=settings.ai_api_base_url,
        knowledge_base_path=settings.knowledge_base_path or None,
    )
    message_processor = MessageProcessor(
        auto_reply_engine=auto_reply_engine,
        response_service=response_service,
        ai_service=ai_service,
    )
    rate_limiter = RateLimiter(
        max_messages=settings.rate_limit_max_messages,
        window_seconds=settings.rate_limit_window_seconds,
    )
    error_monitor = ErrorMonitor()

    application.bot_data["settings"] = settings
    application.bot_data["db_connection"] = db_connection
    application.bot_data["db_repository"] = db_repository
    application.bot_data["admin_ids"] = settings.admin_ids
    application.bot_data["notify_admin_on_message"] = settings.notify_admin_on_message
    application.bot_data["response_service"] = response_service
    application.bot_data["auto_reply_engine"] = auto_reply_engine
    application.bot_data["ai_service"] = ai_service
    application.bot_data["message_processor"] = message_processor
    application.bot_data["rate_limiter"] = rate_limiter
    application.bot_data["error_monitor"] = error_monitor
    application.bot_data["started_at"] = datetime.now(timezone.utc)

    # Priority 1: Public & system commands (7)
    application.add_handler(CommandHandler("start", start_command))
    application.add_handler(CommandHandler("menu", menu_command))
    application.add_handler(CommandHandler("batal", cancel_command))
    application.add_handler(CommandHandler("help", help_command))
    application.add_handler(CommandHandler("status", status_command))
    application.add_handler(CommandHandler("about", about_command))
    application.add_handler(CommandHandler("hapusdata", delete_data_command))

    # Priority 2: Admin commands (12)
    application.add_handler(CommandHandler("admin", admin_command))
    application.add_handler(CommandHandler("stats", stats_command))
    application.add_handler(CommandHandler("inbox", inbox_command))
    application.add_handler(CommandHandler("leads", leads_command))
    application.add_handler(CommandHandler("reply", reply_command))
    application.add_handler(CommandHandler("pause", pause_command))
    application.add_handler(CommandHandler("resume", resume_command))
    application.add_handler(CommandHandler("rules", rules_command))
    application.add_handler(CommandHandler("addrule", addrule_command))
    application.add_handler(CommandHandler("togglerule", togglerule_command))
    application.add_handler(CommandHandler("delrule", delrule_command))
    application.add_handler(CommandHandler("errors", errors_command))

    # Priority 3: Inline Keyboard callbacks (1)
    application.add_handler(CallbackQueryHandler(handle_callback_query))

    # Priority 4: Message handlers — text & non-text attachments (2)
    application.add_handler(
        MessageHandler(filters.TEXT & ~filters.COMMAND, handle_text_message)
    )
    application.add_handler(
        MessageHandler(~filters.TEXT & ~filters.COMMAND, handle_unsupported_message)
    )

    # Register global error handler
    application.add_error_handler(error_handler)
    return application


def run_preflight_check(settings: Settings) -> bool:
    """Validate database initialization and application wiring without polling."""
    application = build_application(settings)
    repo = application.bot_data["db_repository"]
    rules_count = len(repo.list_rules(active_only=False))
    logger.info(
        "Preflight check berhasil (db=%s, rules=%d, ai_enabled=%s).",
        settings.database_path,
        rules_count,
        settings.ai_enabled,
    )
    return True


def main(argv: list[str] | None = None) -> int:
    """Start the Telegram Auto Reply Bot using Long Polling (or --check for preflight)."""
    args = sys.argv[1:] if argv is None else argv
    check_only = "--check" in args

    try:
        settings = load_settings()
    except ConfigurationError as exc:
        setup_logging("ERROR")
        logger.error("Konfigurasi tidak valid: %s", exc)
        return 1

    sensitive_values = [settings.bot_token]
    if settings.ai_api_key:
        sensitive_values.append(settings.ai_api_key)

    setup_logging(
        level=settings.log_level,
        sensitive_values=sensitive_values,
        log_file=settings.log_file or None,
    )

    if check_only:
        try:
            run_preflight_check(settings)
            return 0
        except Exception as exc:
            logger.error("Preflight check gagal: %s", exc)
            return 1

    logger.info(
        "Memulai %s Bot (env=%s, log_level=%s, ai_enabled=%s)...",
        settings.brand_name,
        settings.app_env,
        settings.log_level,
        settings.ai_enabled,
    )

    try:
        application = build_application(settings)
        logger.info("Terhubung ke Telegram Bot API. Menjalankan Long Polling...")
        application.run_polling(allowed_updates=Update.ALL_TYPES)
    except InvalidToken:
        logger.error(
            "TELEGRAM_BOT_TOKEN ditolak oleh Telegram API. "
            "Periksa kembali token dari @BotFather di file .env."
        )
        return 1
    except NetworkError as exc:
        logger.error("Gagal terhubung ke Telegram API (masalah jaringan): %s", exc)
        return 1
    except TelegramError as exc:
        logger.error("Terjadi error Telegram API: %s", exc)
        return 1
    except KeyboardInterrupt:
        logger.info("Bot dihentikan oleh pengguna.")
        return 0

    return 0


if __name__ == "__main__":
    sys.exit(main())
