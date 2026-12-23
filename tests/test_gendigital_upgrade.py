"""Comprehensive tests for the Gendigital.id customer service upgrade."""

from __future__ import annotations

import asyncio
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

from app.config.settings import DEFAULT_KNOWLEDGE_BASE_PATH, Settings
from app.database import DatabaseConnection, DatabaseRepository
from app.handlers import (
    ACCESS_DENIED_MESSAGE,
    cancel_command,
    delete_data_command,
    handle_callback_query,
    handle_text_message,
    handle_unsupported_message,
    inbox_command,
    leads_command,
    menu_command,
    pause_command,
    reply_command,
    resume_command,
    start_command,
)
from app.services import (
    DEFAULT_RULES_PATH,
    AIService,
    AutoReplyEngine,
    BaseAIProvider,
    MessageProcessor,
    ResponseService,
    escape_html,
    should_suppress_fallback,
    split_telegram_message,
)
from app.utils import is_within_business_hours


class _MockAIProvider(BaseAIProvider):
    def __init__(self, reply: str) -> None:
        self._reply = reply
        self.captured_prompt = ""

    async def generate_reply(
        self, user_message: str, *, system_prompt: str
    ) -> str | None:
        self.captured_prompt = system_prompt
        return self._reply


def _build_context(
    tmp_path: Path,
    *,
    admin_ids: tuple[int, ...] = (90001,),
    fallback_cooldown_seconds: int = 90,
) -> SimpleNamespace:
    db = DatabaseConnection(tmp_path / "gendigital_upgrade.db")
    db.initialize()
    repo = DatabaseRepository(db)
    repo.seed_default_rules_from_json(DEFAULT_RULES_PATH)
    repo.sync_admins_from_ids(admin_ids)

    settings = Settings(
        bot_token="123456789:ABCDEFGHIJKLMNOPQRSTUVWXYZ12345",
        admin_ids=admin_ids,
        notify_admin_on_message=True,
        database_path=str(tmp_path / "gendigital_upgrade.db"),
        fallback_cooldown_seconds=fallback_cooldown_seconds,
    )
    response_service = ResponseService()
    engine = AutoReplyEngine.from_repository(repo)
    processor = MessageProcessor(
        auto_reply_engine=engine,
        response_service=response_service,
    )

    sent_counter = {"id": 500}

    async def fake_send_message(**kwargs):
        sent_counter["id"] += 1
        return SimpleNamespace(message_id=sent_counter["id"], **kwargs)

    bot = SimpleNamespace(
        send_message=AsyncMock(side_effect=fake_send_message),
        copy_message=AsyncMock(),
    )

    return SimpleNamespace(
        args=[],
        bot=bot,
        bot_data={
            "settings": settings,
            "db_repository": repo,
            "admin_ids": admin_ids,
            "notify_admin_on_message": True,
            "response_service": response_service,
            "auto_reply_engine": engine,
            "message_processor": processor,
        },
    )


def _make_user(user_id: int, first_name: str = "User", username: str | None = "tester"):
    return SimpleNamespace(
        id=user_id, first_name=first_name, last_name=None, username=username
    )


def _make_text_update(
    user_id: int,
    text: str,
    *,
    first_name: str = "User",
    username: str | None = "tester",
    reply_to_message_id: int | None = None,
    chat_id: int | None = None,
):
    reply_to = (
        SimpleNamespace(message_id=reply_to_message_id)
        if reply_to_message_id is not None
        else None
    )
    msg = SimpleNamespace(
        message_id=100,
        text=text,
        chat=SimpleNamespace(id=chat_id or user_id, send_action=AsyncMock()),
        reply_to_message=reply_to,
        reply_text=AsyncMock(),
    )
    return SimpleNamespace(
        effective_user=_make_user(user_id, first_name=first_name, username=username),
        effective_message=msg,
        callback_query=None,
    )


def _make_callback_update(user_id: int, data: str, *, first_name: str = "User"):
    msg = SimpleNamespace(
        text="Pesan sebelumnya",
        text_html="<b>Pesan sebelumnya</b>",
        reply_text=AsyncMock(),
    )
    query = SimpleNamespace(
        data=data,
        message=msg,
        answer=AsyncMock(),
        edit_message_text=AsyncMock(),
    )
    return SimpleNamespace(
        effective_user=_make_user(user_id, first_name=first_name),
        effective_message=msg,
        callback_query=query,
    )


def test_html_escaping_and_long_message_splitting() -> None:
    """Dynamic input with <, >, &, _, * is escaped safely and long text splits < 4096."""
    dangerous = "Budi_<script>&*test*"
    escaped = escape_html(dangerous)
    assert "&lt;script&gt;" in escaped
    assert "&amp;" in escaped

    start_msg = ResponseService.build_start_message(first_name=dangerous)
    assert "<script>" not in start_msg
    assert "&lt;script&gt;" in start_msg

    long_text = ("Paragraf pengujian layanan Gendigital.id.\n\n") * 200
    chunks = split_telegram_message(long_text, max_length=1000)
    assert len(chunks) > 1
    assert all(len(c) <= 1000 for c in chunks)


def test_start_deep_links_and_inline_menu_navigation(tmp_path: Path) -> None:
    """Deep-link /start payloads and Inline Keyboard callbacks render expected views."""
    context = _build_context(tmp_path)

    async def run_nav() -> None:
        # Deep-link: /start proj_hpp
        context.args = ["proj_hpp"]
        u_hpp = _make_text_update(1001, "/start proj_hpp")
        await start_command(u_hpp, context)
        hpp_text = u_hpp.effective_message.reply_text.await_args.args[0]
        assert "https://github.com/Shdyt13/Aplikasi-Cek-HPP" in hpp_text
        assert "https://github.com/Shdyt13/smart-inventory-manajement" in hpp_text

        # Deep-link: /start promo_konsultasi
        context.args = ["promo_konsultasi"]
        u_promo = _make_text_update(1001, "/start promo_konsultasi")
        await start_command(u_promo, context)
        promo_text = u_promo.effective_message.reply_text.await_args.args[0]
        assert "Konsultasi" in promo_text

        # Callback navigation: services -> portfolio -> faq -> main
        for cb_data, expected in [
            ("menu:services", "Otomasi Sistem"),
            ("menu:portfolio", "benan-resort-booking"),
            ("menu:faq", "08:00"),
            ("menu:main", "Gendigital.id"),
        ]:
            cb_upd = _make_callback_update(1001, cb_data)
            await handle_callback_query(cb_upd, context)
            cb_upd.callback_query.answer.assert_awaited_once()
            edited_text = cb_upd.callback_query.edit_message_text.await_args.args[0]
            assert expected in edited_text

    asyncio.run(run_nav())


def test_guided_4_step_consultation_intake_and_cancel(tmp_path: Path) -> None:
    """Complete 4-step intake creates GD-YYYY-XXXX ticket and notifies admin; /batal cancels."""
    context = _build_context(tmp_path, admin_ids=(90001,))
    repo: DatabaseRepository = context.bot_data["db_repository"]

    async def run_intake() -> None:
        # Step 1: start intake
        u1 = _make_callback_update(2002, "intake:start", first_name="Rina")
        await handle_callback_query(u1, context)
        assert repo.get_or_create_session(2002).current_step == "ask_segment"

        # Step 2: choose segment
        u2 = _make_callback_update(2002, "intake:seg:mahasiswa", first_name="Rina")
        await handle_callback_query(u2, context)
        assert repo.get_or_create_session(2002).current_step == "ask_service"

        # Step 3: choose service
        u3 = _make_callback_update(2002, "intake:svc:ai", first_name="Rina")
        await handle_callback_query(u3, context)
        assert repo.get_or_create_session(2002).current_step == "ask_brief"

        # Step 4: send brief text (with special chars to verify HTML escaping)
        u4 = _make_text_update(
            2002,
            "Saya ingin riset OCR KTP & faktur <500 dokumen>",
            first_name="Rina",
        )
        await handle_text_message(u4, context)
        assert repo.get_or_create_session(2002).current_step == "ask_contact"

        # Step 5: finish via Telegram account button
        u5 = _make_callback_update(2002, "intake:contact:telegram", first_name="Rina")
        await handle_callback_query(u5, context)

        assert repo.get_or_create_session(2002).current_step == "idle"
        tickets = repo.list_tickets()
        assert len(tickets) == 1
        t = tickets[0]
        assert t.ticket_code.startswith("GD-")
        assert t.segment == "Mahasiswa / Riset"
        assert "OCR" in t.service_type
        assert t.status == "new"

        # Admin was notified with ticket card and bridge mapping saved
        context.bot.send_message.assert_awaited()
        last_sent = context.bot.send_message.await_args.kwargs
        assert last_sent["chat_id"] == 90001
        assert t.ticket_code in last_sent["text"]
        assert "&lt;500 dokumen&gt;" in last_sent["text"]

        # Test /batal during a new draft
        await handle_callback_query(_make_callback_update(2002, "intake:start"), context)
        assert repo.get_or_create_session(2002).current_step == "ask_segment"
        u_cancel = _make_text_update(2002, "/batal")
        await cancel_command(u_cancel, context)
        assert repo.get_or_create_session(2002).current_step == "idle"

    asyncio.run(run_intake())


def test_human_handoff_reply_bridge_and_admin_commands(tmp_path: Path) -> None:
    """Human handoff pauses bot; admin Reply Bridge & /reply work; non-admin is blocked."""
    context = _build_context(tmp_path, admin_ids=(90001,))
    repo: DatabaseRepository = context.bot_data["db_repository"]

    async def run_handoff() -> None:
        # Customer triggers Bicara dengan Tim -> mode becomes human_active
        cb_handoff = _make_callback_update(3003, "menu:handoff", first_name="Dedi")
        await handle_callback_query(cb_handoff, context)
        assert repo.get_or_create_session(3003).mode == "human_active"

        # Capture admin notification message_id stored in bridge
        admin_notif_msg_id = 501
        bridge = repo.lookup_bridge_message(
            admin_chat_id=90001, admin_message_id=admin_notif_msg_id
        )
        assert bridge is not None
        assert bridge.customer_user_id == 3003

        # Customer sends message while in human_active -> bot does NOT auto-reply
        u_customer = _make_text_update(3003, "Halo tim, saya butuh sistem gudang")
        await handle_text_message(u_customer, context)
        u_customer.effective_message.reply_text.assert_not_awaited()

        # Non-admin tries to abuse reply bridge -> ignored (treated as normal text, not bridged)
        u_non_admin_reply = _make_text_update(
            77777, "Pura-pura admin", reply_to_message_id=admin_notif_msg_id, chat_id=90001
        )
        prev_calls = context.bot.send_message.await_count
        await handle_text_message(u_non_admin_reply, context)
        # Ensure customer 3003 did NOT receive a message from non-admin
        for call in context.bot.send_message.await_args_list[prev_calls:]:
            assert call.kwargs.get("chat_id") != 3003

        # Authorized admin replies to bridged notification -> forwarded to customer 3003
        u_admin_reply = _make_text_update(
            90001,
            "Halo Dedi, silakan ceritakan jumlah gudangnya ya.",
            reply_to_message_id=admin_notif_msg_id,
            chat_id=90001,
        )
        await handle_text_message(u_admin_reply, context)
        last_sent = context.bot.send_message.await_args.kwargs
        assert last_sent["chat_id"] == 3003
        assert "Balasan dari Tim Gendigital.id" in last_sent["text"]
        assert "jumlah gudangnya" in last_sent["text"]

        # Admin commands: /pause, /resume, /reply, /leads, /inbox (non-admin denied)
        for cmd in (leads_command, reply_command, pause_command, resume_command):
            u_denied = _make_text_update(77777, "/cmd")
            await cmd(u_denied, context)
            assert u_denied.effective_message.reply_text.await_args.args[0] == ACCESS_DENIED_MESSAGE

        context.args = ["3003"]
        u_resume = _make_text_update(90001, "/resume 3003")
        await resume_command(u_resume, context)
        assert repo.get_or_create_session(3003).mode == "bot"

        context.args = ["3003"]
        u_pause = _make_text_update(90001, "/pause 3003")
        await pause_command(u_pause, context)
        assert repo.get_or_create_session(3003).mode == "human_active"

        # Admin /reply by user_id
        context.args = ["3003", "Halo", "dari", "/reply"]
        u_reply_cmd = _make_text_update(90001, "/reply 3003 Halo dari /reply")
        await reply_command(u_reply_cmd, context)
        assert context.bot.send_message.await_args.kwargs["chat_id"] == 3003

        # Admin /inbox shows WIB timestamp and session mode
        context.args = ["5"]
        u_inbox = _make_text_update(90001, "/inbox 5")
        await inbox_command(u_inbox, context)
        inbox_text = u_inbox.effective_message.reply_text.await_args.args[0]
        assert "WIB" in inbox_text
        assert "human_active" in inbox_text

        # Customer runs /menu -> returns to bot mode
        u_menu = _make_text_update(3003, "/menu")
        await menu_command(u_menu, context)
        assert repo.get_or_create_session(3003).mode == "bot"

    asyncio.run(run_handoff())


def test_fallback_cooldown_and_business_hours_check(tmp_path: Path) -> None:
    """Repeated unknown messages within cooldown suppress duplicate fallback replies."""
    now_utc = datetime(2026, 12, 23, 10, 0, 0, tzinfo=timezone.utc)
    recent_ts = (now_utc - timedelta(seconds=20)).strftime("%Y-%m-%dT%H:%M:%S%z")
    old_ts = (now_utc - timedelta(seconds=120)).strftime("%Y-%m-%dT%H:%M:%S%z")

    assert should_suppress_fallback(recent_ts, cooldown_seconds=90, now=now_utc) is True
    assert should_suppress_fallback(old_ts, cooldown_seconds=90, now=now_utc) is False

    # Business hours WIB check (UTC+7): 09:00 WIB open, 22:00 WIB closed
    wib_tz = timezone(timedelta(hours=7))
    assert is_within_business_hours(
        "08:00", "20:00", "Asia/Jakarta", now=datetime(2026, 12, 23, 9, 0, tzinfo=wib_tz)
    ) is True
    assert is_within_business_hours(
        "08:00", "20:00", "Asia/Jakarta", now=datetime(2026, 12, 23, 22, 0, tzinfo=wib_tz)
    ) is False

    # Integration: 2 unknown messages in a row -> first replies, second suppressed by cooldown
    context = _build_context(tmp_path, fallback_cooldown_seconds=90)

    async def run_cooldown() -> None:
        u1 = _make_text_update(4004, "Kalimat acak pertama xyz")
        u2 = _make_text_update(4004, "Kalimat acak kedua xyz")
        await handle_text_message(u1, context)
        await handle_text_message(u2, context)
        u1.effective_message.reply_text.assert_awaited_once()
        u2.effective_message.reply_text.assert_not_awaited()

    asyncio.run(run_cooldown())


def test_non_text_attachment_and_delete_data_command(tmp_path: Path) -> None:
    """Non-text attachment is acknowledged politely, logged, and forwarded to admin."""
    context = _build_context(tmp_path, admin_ids=(90001,))
    repo: DatabaseRepository = context.bot_data["db_repository"]

    photo_msg = SimpleNamespace(
        message_id=202,
        text=None,
        caption="Ini contoh struk untuk OCR",
        photo=[SimpleNamespace(file_id="abc")],
        document=None,
        voice=None,
        audio=None,
        video=None,
        sticker=None,
        chat=SimpleNamespace(id=5005, send_action=AsyncMock()),
        reply_to_message=None,
        reply_text=AsyncMock(),
    )
    photo_update = SimpleNamespace(
        effective_user=_make_user(5005, first_name="Fajar"),
        effective_message=photo_msg,
    )

    async def run_media_and_privacy() -> None:
        await handle_unsupported_message(photo_update, context)
        photo_msg.reply_text.assert_awaited_once()
        assert "foto" in photo_msg.reply_text.await_args.args[0].lower()
        context.bot.copy_message.assert_awaited_once()
        assert repo.count_conversations() == 1

        # /hapusdata
        u_del = _make_text_update(5005, "/hapusdata", first_name="Fajar")
        await delete_data_command(u_del, context)
        assert "Penghapusan Data" in u_del.effective_message.reply_text.await_args.args[0]

    asyncio.run(run_media_and_privacy())


def test_ai_service_guardrails_and_official_knowledge_base() -> None:
    """AIService loads official Gendigital.id KB and includes strict no-hallucination rules."""
    provider = _MockAIProvider(reply="Kami menyediakan layanan Web App, AI/OCR, dan Otomasi.")
    kb_text = Path(DEFAULT_KNOWLEDGE_BASE_PATH).read_text(encoding="utf-8")
    ai = AIService(enabled=True, provider=provider, knowledge_base_text=kb_text)

    reply = asyncio.run(ai.generate_fallback_reply("Apa saja layanan Gendigital.id?"))
    assert reply is not None
    assert "DILARANG mengarang harga" in provider.captured_prompt
    assert "https://github.com/Shdyt13/Aplikasi-Cek-HPP" in provider.captured_prompt
    assert "https://github.com/Shdyt13/smart-inventory-manajement" in provider.captured_prompt
    assert "https://github.com/Shdyt13/benan-resort-booking" in provider.captured_prompt


def test_idempotent_migration_preserves_legacy_sqlite_data(tmp_path: Path) -> None:
    """Upgrading an older bot.db with existing users/conversations must keep all old data intact."""
    db_file = tmp_path / "legacy_bot.db"
    conn = sqlite3.connect(str(db_file))
    conn.executescript(
        """
        CREATE TABLE users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            telegram_id INTEGER NOT NULL UNIQUE,
            username TEXT,
            first_name TEXT,
            last_name TEXT,
            created_at TEXT NOT NULL DEFAULT (datetime('now')),
            updated_at TEXT NOT NULL DEFAULT (datetime('now'))
        );
        INSERT INTO users (telegram_id, username, first_name)
        VALUES (9108197134, 'gendigital_id', 'Gendigital.id');
        """
    )
    conn.commit()
    conn.close()

    # Now run new schema initialization
    db = DatabaseConnection(db_file)
    db.initialize()
    repo = DatabaseRepository(db)

    legacy_user = repo.get_user_by_telegram_id(9108197134)
    assert legacy_user is not None
    assert legacy_user.username == "gendigital_id"

    # New tables are immediately usable
    session = repo.get_or_create_session(9108197134)
    assert session.mode == "bot"
    assert session.current_step == "idle"
