"""Unit and integration tests for Phase 5: Admin, Status/About, AI, RateLimit, ErrorMonitor."""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

from app.database import DatabaseConnection, DatabaseRepository
from app.handlers import (
    ACCESS_DENIED_MESSAGE,
    about_command,
    addrule_command,
    admin_command,
    delrule_command,
    errors_command,
    handle_text_message,
    inbox_command,
    rules_command,
    stats_command,
    status_command,
    togglerule_command,
)
from app.services import (
    DEFAULT_FALLBACK_RESPONSE,
    DEFAULT_RULES_PATH,
    AIService,
    AutoReplyEngine,
    BaseAIProvider,
    MessageProcessor,
    ResponseService,
)
from app.services.response_service import RATE_LIMIT_REPLY
from app.utils import ErrorMonitor, RateLimiter


class _FakeAIProvider(BaseAIProvider):
    def __init__(self, reply: str | None = None, should_fail: bool = False) -> None:
        self._reply = reply
        self._should_fail = should_fail
        self.last_system_prompt: str = ""

    async def generate_reply(
        self, user_message: str, *, system_prompt: str
    ) -> str | None:
        self.last_system_prompt = system_prompt
        if self._should_fail:
            raise RuntimeError("AI provider timeout")
        return self._reply


def _make_context(
    tmp_path: Path,
    *,
    admin_ids: tuple[int, ...] = (90001,),
    ai_service: AIService | None = None,
    rate_limiter: RateLimiter | None = None,
) -> SimpleNamespace:
    db = DatabaseConnection(tmp_path / "phase5.db")
    db.initialize()
    repo = DatabaseRepository(db)
    repo.seed_default_rules_from_json(DEFAULT_RULES_PATH)
    repo.sync_admins_from_ids(admin_ids)

    response_service = ResponseService()
    engine = AutoReplyEngine.from_repository(repo)
    ai = ai_service or AIService(enabled=False)
    processor = MessageProcessor(
        auto_reply_engine=engine,
        response_service=response_service,
        ai_service=ai,
    )
    monitor = ErrorMonitor()

    return SimpleNamespace(
        args=[],
        bot=SimpleNamespace(send_message=AsyncMock()),
        bot_data={
            "db_repository": repo,
            "admin_ids": admin_ids,
            "notify_admin_on_message": True,
            "response_service": response_service,
            "auto_reply_engine": engine,
            "ai_service": ai,
            "message_processor": processor,
            "rate_limiter": rate_limiter,
            "error_monitor": monitor,
            "started_at": datetime.now(timezone.utc),
        },
    )


def _make_update(user_id: int, text: str = "") -> SimpleNamespace:
    return SimpleNamespace(
        effective_user=SimpleNamespace(
            id=user_id, username=f"user_{user_id}", first_name="Tester", last_name=None
        ),
        effective_message=SimpleNamespace(text=text, reply_text=AsyncMock()),
    )


def test_tc009_non_admin_denied_all_admin_commands(tmp_path: Path) -> None:
    """TC-009: Non-admin user running any admin command must be denied."""
    context = _make_context(tmp_path, admin_ids=(90001,))
    non_admin_id = 12345

    admin_handlers = [
        admin_command,
        stats_command,
        rules_command,
        addrule_command,
        togglerule_command,
        delrule_command,
        errors_command,
        inbox_command,
    ]

    async def run_all() -> None:
        for handler in admin_handlers:
            update = _make_update(non_admin_id)
            await handler(update, context)
            update.effective_message.reply_text.assert_awaited_once()
            assert (
                update.effective_message.reply_text.await_args.args[0]
                == ACCESS_DENIED_MESSAGE
            )

    asyncio.run(run_all())


def test_admin_can_manage_rules_and_reload_engine(tmp_path: Path) -> None:
    """Admin can add, list, toggle, and delete rules with immediate engine reload."""
    context = _make_context(tmp_path, admin_ids=(90001,))
    engine: AutoReplyEngine = context.bot_data["auto_reply_engine"]

    async def run_admin_flow() -> None:
        # 1. /addrule
        context.args = ["garansi|120|garansi,klaim|Semua", "produk", "bergaransi", "1", "tahun."]
        u1 = _make_update(90001)
        await addrule_command(u1, context)
        assert "berhasil ditambahkan" in u1.effective_message.reply_text.await_args.args[0]
        assert engine.match("Apakah ada garansi?").rule_name == "garansi"

        # 2. /rules
        context.args = []
        u2 = _make_update(90001)
        await rules_command(u2, context)
        assert "<b>garansi</b> [ON]" in u2.effective_message.reply_text.await_args.args[0]

        # 3. /togglerule off
        context.args = ["garansi", "off"]
        u3 = _make_update(90001)
        await togglerule_command(u3, context)
        assert "dinonaktifkan" in u3.effective_message.reply_text.await_args.args[0]
        assert engine.match("Apakah ada garansi?").matched is False

        # 4. /delrule
        context.args = ["garansi"]
        u4 = _make_update(90001)
        await delrule_command(u4, context)
        assert "berhasil dihapus" in u4.effective_message.reply_text.await_args.args[0]
        assert context.bot_data["db_repository"].get_rule_by_name("garansi") is None

    asyncio.run(run_admin_flow())


def test_status_about_stats_and_errors_commands(tmp_path: Path) -> None:
    """System commands /status & /about and admin /stats & /errors work properly."""
    context = _make_context(tmp_path, admin_ids=(90001,))
    monitor: ErrorMonitor = context.bot_data["error_monitor"]
    monitor.record(ValueError("Contoh error pengujian"))

    async def run_checks() -> None:
        u_status = _make_update(111)
        await status_command(u_status, context)
        status_text = u_status.effective_message.reply_text.await_args.args[0]
        assert "Online" in status_text
        assert "Nonaktif" in status_text

        u_about = _make_update(111)
        await about_command(u_about, context)
        assert "Gendigital.id" in u_about.effective_message.reply_text.await_args.args[0]

        u_stats = _make_update(90001)
        await stats_command(u_stats, context)
        stats_text = u_stats.effective_message.reply_text.await_args.args[0]
        assert "Total Error Tercatat:</b> 1" in stats_text

        u_errors = _make_update(90001)
        await errors_command(u_errors, context)
        err_text = u_errors.effective_message.reply_text.await_args.args[0]
        assert "ValueError" in err_text
        assert "Contoh error pengujian" in err_text

    asyncio.run(run_checks())


def test_rate_limiter_blocks_spam_and_resets_after_window(tmp_path: Path) -> None:
    """RateLimiter throttles excessive messages and recovers after time window."""
    limiter = RateLimiter(max_messages=2, window_seconds=10)
    assert limiter.is_allowed(42, now=100.0) is True
    assert limiter.is_allowed(42, now=101.0) is True
    assert limiter.is_allowed(42, now=102.0) is False
    # After 10s window elapses, allowed again
    assert limiter.is_allowed(42, now=111.0) is True

    # Integration with handle_text_message
    context = _make_context(tmp_path, rate_limiter=RateLimiter(max_messages=1, window_seconds=60))

    async def send_two() -> None:
        u1 = _make_update(77, text="Halo")
        u2 = _make_update(77, text="Halo lagi")
        await handle_text_message(u1, context)
        await handle_text_message(u2, context)
        assert "Halo juga" in u1.effective_message.reply_text.await_args.args[0]
        u2.effective_message.reply_text.assert_awaited_once()
        assert u2.effective_message.reply_text.await_args.args[0] == RATE_LIMIT_REPLY

    asyncio.run(send_two())


def test_optional_ai_fallback_with_knowledge_base_and_error_resilience() -> None:
    """AI fallback runs only when rules don't match, uses KB, and falls back safely on error."""
    provider = _FakeAIProvider(reply="Jawaban AI kontekstual.")
    ai = AIService(
        enabled=True,
        provider=provider,
        knowledge_base_text="Kami adalah toko digital Gendigital.",
    )
    processor = MessageProcessor(ai_service=ai)

    async def run_ai_checks() -> None:
        # Rule match still takes priority over AI (Section 7.3)
        rule_res = await processor.process_text_async("Halo")
        assert rule_res.status == "matched_rule"

        # Unknown text triggers AI fallback with Knowledge Base in system prompt
        ai_res = await processor.process_text_async("Apakah bisa integrasi ERP SAP custom?")
        assert ai_res.status == "ai_response"
        assert ai_res.reply_text == "Jawaban AI kontekstual."
        assert "Gendigital" in provider.last_system_prompt

        # If AI fails, gracefully fall back to default response
        failing_processor = MessageProcessor(
            ai_service=AIService(enabled=True, provider=_FakeAIProvider(should_fail=True))
        )
        fallback_res = await failing_processor.process_text_async("Pertanyaan acak xyz")
        assert fallback_res.status == "default_fallback"
        assert fallback_res.reply_text == DEFAULT_FALLBACK_RESPONSE

    asyncio.run(run_ai_checks())


def test_admin_notification_and_inbox_command(tmp_path: Path) -> None:
    """Non-admin messages notify admin in real time and appear in /inbox; admin does not self-notify."""
    context = _make_context(tmp_path, admin_ids=(90001,))

    async def run_flow() -> None:
        # 1. Message from regular user -> triggers notification to admin 90001
        user_update = _make_update(55555, text="Halo, mau tanya harga")
        await handle_text_message(user_update, context)

        context.bot.send_message.assert_awaited_once()
        call_kwargs = context.bot.send_message.await_args.kwargs
        assert call_kwargs["chat_id"] == 90001
        assert "Halo, mau tanya harga" in call_kwargs["text"]
        assert "55555" in call_kwargs["text"]

        # 2. Message from admin himself -> should NOT trigger self-notification
        admin_msg_update = _make_update(90001, text="Tes dari admin")
        await handle_text_message(admin_msg_update, context)
        assert context.bot.send_message.await_count == 1

        # 3. Admin runs /inbox -> sees recent messages
        inbox_update = _make_update(90001)
        await inbox_command(inbox_update, context)
        inbox_text = inbox_update.effective_message.reply_text.await_args.args[0]
        assert "Inbox" in inbox_text
        assert "Halo, mau tanya harga" in inbox_text

    asyncio.run(run_flow())
