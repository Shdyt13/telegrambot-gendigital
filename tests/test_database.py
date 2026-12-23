"""Unit and integration tests for Phase 4 SQLite database layer."""

from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

from app.database import DatabaseConnection, DatabaseRepository
from app.handlers import handle_text_message, start_command
from app.services import (
    DEFAULT_RULES_PATH,
    AutoReplyEngine,
    MessageProcessor,
    ResponseService,
)


def _make_repo(tmp_path: Path, filename: str = "test_bot.db") -> DatabaseRepository:
    db = DatabaseConnection(tmp_path / filename)
    db.initialize()
    return DatabaseRepository(db)


def test_user_upsert_create_and_update(tmp_path: Path) -> None:
    """Upsert should create a user and update profile fields on subsequent calls."""
    repo = _make_repo(tmp_path)

    created = repo.upsert_user(
        telegram_id=10001,
        username="budi_lama",
        first_name="Budi",
        last_name="Santoso",
    )
    assert created.telegram_id == 10001
    assert created.username == "budi_lama"
    assert repo.count_users() == 1

    updated = repo.upsert_user(
        telegram_id=10001,
        username="budi_baru",
        first_name="Budi",
        last_name="Wijaya",
    )
    assert updated.id == created.id
    assert updated.username == "budi_baru"
    assert updated.last_name == "Wijaya"
    assert repo.count_users() == 1


def test_rules_and_keywords_crud(tmp_path: Path) -> None:
    """Full CRUD lifecycle for auto_reply_rules and keywords."""
    repo = _make_repo(tmp_path)

    # Create
    created = repo.create_rule(
        rule_name="shipping",
        response_text="Pengiriman tersedia ke seluruh Indonesia.",
        keywords=["ongkir", "kirim", "Ongkir"],
        category="pengiriman",
        priority=70,
    )
    assert created.rule_name == "shipping"
    assert created.keywords == ("ongkir", "kirim")
    assert created.is_active is True

    # Add & remove keyword
    assert repo.add_keyword("shipping", "ekspedisi") is True
    assert repo.add_keyword("shipping", "ekspedisi") is False  # duplicate ignored
    fetched = repo.get_rule_by_name("shipping")
    assert fetched is not None
    assert "ekspedisi" in fetched.keywords

    assert repo.remove_keyword("shipping", "kirim") is True
    fetched = repo.get_rule_by_name("shipping")
    assert fetched is not None
    assert "kirim" not in fetched.keywords

    # Update & toggle active
    updated = repo.update_rule(
        "shipping",
        response_text="Gratis ongkir untuk wilayah Jabodetabek.",
        priority=95,
    )
    assert updated is not None
    assert updated.priority == 95
    assert "Gratis ongkir" in updated.response_text

    assert repo.set_rule_active("shipping", False) is True
    assert len(repo.list_rules(active_only=True)) == 0
    assert len(repo.list_rules(active_only=False)) == 1

    # Delete
    assert repo.delete_rule("shipping") is True
    assert repo.get_rule_by_name("shipping") is None


def test_seed_default_rules_is_idempotent(tmp_path: Path) -> None:
    """Seeding default rules from JSON should only populate when DB is empty."""
    repo = _make_repo(tmp_path)

    first_seed = repo.seed_default_rules_from_json(DEFAULT_RULES_PATH)
    second_seed = repo.seed_default_rules_from_json(DEFAULT_RULES_PATH)

    assert first_seed >= 5
    assert second_seed == 0
    assert len(repo.list_rules()) == first_seed


def test_admin_users_management(tmp_path: Path) -> None:
    """Admin users can be added, synced, and verified by Telegram ID."""
    repo = _make_repo(tmp_path)

    repo.sync_admins_from_ids([999001, 999002])

    assert repo.is_admin(999001) is True
    assert repo.is_admin(999002) is True
    assert repo.is_admin(123456) is False
    assert len(repo.list_admins()) == 2


def test_tc010_data_persists_after_restart(tmp_path: Path) -> None:
    """TC-010: Saved rules, users, and conversations survive a simulated bot restart."""
    db_file = tmp_path / "persistent.db"

    # --- Session 1 (before restart) ---
    db1 = DatabaseConnection(db_file)
    db1.initialize()
    repo1 = DatabaseRepository(db1)
    repo1.seed_default_rules_from_json(DEFAULT_RULES_PATH)
    repo1.create_rule(
        rule_name="promo_ramadan",
        response_text="Promo spesial tersedia minggu ini!",
        keywords=["promo", "diskon"],
        category="promo",
        priority=110,
    )
    user1 = repo1.upsert_user(telegram_id=55501, username="ani", first_name="Ani")
    repo1.log_conversation(
        user_id=user1.id,
        incoming_message="Ada promo?",
        outgoing_message="Promo spesial tersedia minggu ini!",
        status="matched_rule",
    )

    # --- Session 2 (after restart with fresh connection & engine) ---
    db2 = DatabaseConnection(db_file)
    db2.initialize()
    repo2 = DatabaseRepository(db2)
    engine2 = AutoReplyEngine.from_repository(repo2)

    persisted_user = repo2.get_user_by_telegram_id(55501)
    assert persisted_user is not None
    assert persisted_user.first_name == "Ani"

    logs = repo2.get_user_conversations(persisted_user.id)
    assert len(logs) == 1
    assert logs[0].incoming_message == "Ada promo?"

    match = engine2.match("Apakah ada diskon hari ini?")
    assert match.matched is True
    assert match.rule_name == "promo_ramadan"


def test_handlers_persist_user_and_conversation_logs(tmp_path: Path) -> None:
    """Handlers should automatically save user profile and conversation logs to SQLite."""
    repo = _make_repo(tmp_path)
    repo.seed_default_rules_from_json(DEFAULT_RULES_PATH)

    response_service = ResponseService()
    engine = AutoReplyEngine.from_repository(repo)
    processor = MessageProcessor(
        auto_reply_engine=engine,
        response_service=response_service,
    )
    context = SimpleNamespace(
        bot_data={
            "db_repository": repo,
            "response_service": response_service,
            "auto_reply_engine": engine,
            "message_processor": processor,
        }
    )

    user = SimpleNamespace(
        id=77701,
        username="rudi",
        first_name="Rudi",
        last_name="Hartono",
    )
    start_update = SimpleNamespace(
        effective_user=user,
        effective_message=SimpleNamespace(text="/start", reply_text=AsyncMock()),
    )
    text_update = SimpleNamespace(
        effective_user=user,
        effective_message=SimpleNamespace(text="Berapa harga paket?", reply_text=AsyncMock()),
    )

    async def run_flow() -> None:
        await start_command(start_update, context)
        await handle_text_message(text_update, context)

    asyncio.run(run_flow())

    stored_user = repo.get_user_by_telegram_id(77701)
    assert stored_user is not None
    assert stored_user.username == "rudi"
    assert repo.count_conversations() == 2

    history = repo.get_user_conversations(stored_user.id)
    assert history[0].incoming_message == "Berapa harga paket?"
    assert history[0].status == "matched_rule"
    assert history[1].incoming_message == "/start"
    assert history[1].status == "command_start"
