"""Data models and CRUD repository for SQLite persistence."""

from __future__ import annotations

import json
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.database.connection import DatabaseConnection


@dataclass(frozen=True)
class UserRecord:
    """Stored Telegram user profile."""

    id: int
    telegram_id: int
    username: str | None
    first_name: str | None
    last_name: str | None
    created_at: str
    updated_at: str


@dataclass(frozen=True)
class RuleRecord:
    """Stored auto-reply rule along with its keywords."""

    id: int
    rule_name: str
    category: str
    response_text: str
    priority: int
    is_active: bool
    keywords: tuple[str, ...]
    created_at: str


@dataclass(frozen=True)
class ConversationRecord:
    """Stored conversation log entry."""

    id: int
    user_id: int
    incoming_message: str
    outgoing_message: str
    status: str
    created_at: str


@dataclass(frozen=True)
class RecentConversationRecord:
    """Conversation entry joined with sender profile and session mode for admin inbox."""

    id: int
    telegram_id: int
    username: str | None
    first_name: str | None
    incoming_message: str
    outgoing_message: str
    status: str
    created_at: str
    session_mode: str = "bot"


@dataclass(frozen=True)
class UserSessionRecord:
    """Tracks a user's bot/human mode, guided intake step, and fallback cooldown."""

    user_id: int
    mode: str
    current_step: str
    draft_payload: dict[str, Any]
    entry_source: str
    last_fallback_at: str | None
    updated_at: str


@dataclass(frozen=True)
class ConsultationTicketRecord:
    """Stored consultation intake ticket."""

    id: int
    ticket_code: str
    user_id: int
    username: str | None
    full_name: str | None
    segment: str
    service_type: str
    brief: str
    contact_info: str
    status: str
    admin_note: str
    created_at: str
    updated_at: str


@dataclass(frozen=True)
class AdminBridgeRecord:
    """Maps an admin notification message ID back to the customer chat & optional ticket."""

    id: int
    admin_chat_id: int
    admin_message_id: int
    customer_user_id: int
    ticket_code: str | None
    created_at: str


@dataclass(frozen=True)
class AdminUserRecord:
    """Stored administrator record."""

    id: int
    telegram_id: int
    role: str
    created_at: str


class DatabaseRepository:
    """Repository encapsulating CRUD operations for all database tables."""

    def __init__(self, db: DatabaseConnection) -> None:
        self._db = db

    @property
    def db(self) -> DatabaseConnection:
        """Return underlying DatabaseConnection."""
        return self._db

    # ------------------------------------------------------------------
    # Users CRUD (FR-007)
    # ------------------------------------------------------------------

    def upsert_user(
        self,
        telegram_id: int,
        username: str | None = None,
        first_name: str | None = None,
        last_name: str | None = None,
    ) -> UserRecord:
        """Insert a new Telegram user or update an existing user's profile."""
        with self._db.connect() as conn:
            conn.execute(
                """
                INSERT INTO users (telegram_id, username, first_name, last_name)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(telegram_id) DO UPDATE SET
                    username = excluded.username,
                    first_name = excluded.first_name,
                    last_name = excluded.last_name,
                    updated_at = datetime('now')
                """,
                (telegram_id, username, first_name, last_name),
            )
            row = conn.execute(
                "SELECT * FROM users WHERE telegram_id = ?",
                (telegram_id,),
            ).fetchone()

        return self._row_to_user(row)

    def get_user_by_telegram_id(self, telegram_id: int) -> UserRecord | None:
        """Fetch a user by Telegram User ID."""
        with self._db.connect() as conn:
            row = conn.execute(
                "SELECT * FROM users WHERE telegram_id = ?",
                (telegram_id,),
            ).fetchone()
        return self._row_to_user(row) if row else None

    def count_users(self) -> int:
        """Return total number of registered users."""
        with self._db.connect() as conn:
            row = conn.execute("SELECT COUNT(*) AS total FROM users").fetchone()
        return int(row["total"])

    # ------------------------------------------------------------------
    # Auto Reply Rules & Keywords CRUD
    # ------------------------------------------------------------------

    def create_rule(
        self,
        rule_name: str,
        response_text: str,
        keywords: Iterable[str],
        *,
        category: str = "umum",
        priority: int = 0,
        is_active: bool = True,
    ) -> RuleRecord:
        """Create a new auto-reply rule and attach its keywords."""
        clean_name = rule_name.strip()
        clean_keywords = self._normalize_keywords(keywords)

        with self._db.connect() as conn:
            cursor = conn.execute(
                """
                INSERT INTO auto_reply_rules
                    (rule_name, category, response_text, priority, is_active)
                VALUES (?, ?, ?, ?, ?)
                """,
                (clean_name, category.strip() or "umum", response_text, priority, int(is_active)),
            )
            rule_id = int(cursor.lastrowid)
            for kw in clean_keywords:
                conn.execute(
                    "INSERT OR IGNORE INTO keywords (rule_id, keyword) VALUES (?, ?)",
                    (rule_id, kw),
                )
            row = conn.execute(
                "SELECT * FROM auto_reply_rules WHERE id = ?",
                (rule_id,),
            ).fetchone()
            kw_rows = conn.execute(
                "SELECT keyword FROM keywords WHERE rule_id = ? ORDER BY id ASC",
                (rule_id,),
            ).fetchall()

        return self._row_to_rule(row, [r["keyword"] for r in kw_rows])

    def get_rule_by_name(self, rule_name: str) -> RuleRecord | None:
        """Fetch a single rule by its unique rule_name."""
        with self._db.connect() as conn:
            row = conn.execute(
                "SELECT * FROM auto_reply_rules WHERE rule_name = ?",
                (rule_name.strip(),),
            ).fetchone()
            if not row:
                return None
            kw_rows = conn.execute(
                "SELECT keyword FROM keywords WHERE rule_id = ? ORDER BY id ASC",
                (row["id"],),
            ).fetchall()
        return self._row_to_rule(row, [r["keyword"] for r in kw_rows])

    def list_rules(self, *, active_only: bool = False) -> list[RuleRecord]:
        """List all auto-reply rules ordered by priority descending."""
        query = "SELECT * FROM auto_reply_rules"
        if active_only:
            query += " WHERE is_active = 1"
        query += " ORDER BY priority DESC, id ASC"

        with self._db.connect() as conn:
            rule_rows = conn.execute(query).fetchall()
            if not rule_rows:
                return []

            kw_rows = conn.execute(
                "SELECT rule_id, keyword FROM keywords ORDER BY id ASC"
            ).fetchall()

        kw_map: dict[int, list[str]] = {}
        for kr in kw_rows:
            kw_map.setdefault(int(kr["rule_id"]), []).append(str(kr["keyword"]))

        return [
            self._row_to_rule(row, kw_map.get(int(row["id"]), []))
            for row in rule_rows
        ]

    def update_rule(
        self,
        rule_name: str,
        *,
        response_text: str | None = None,
        category: str | None = None,
        priority: int | None = None,
        is_active: bool | None = None,
        keywords: Iterable[str] | None = None,
    ) -> RuleRecord | None:
        """Update fields of an existing rule identified by rule_name."""
        existing = self.get_rule_by_name(rule_name)
        if existing is None:
            return None

        new_response = response_text if response_text is not None else existing.response_text
        new_category = category if category is not None else existing.category
        new_priority = priority if priority is not None else existing.priority
        new_active = is_active if is_active is not None else existing.is_active

        with self._db.connect() as conn:
            conn.execute(
                """
                UPDATE auto_reply_rules
                SET response_text = ?, category = ?, priority = ?, is_active = ?
                WHERE id = ?
                """,
                (new_response, new_category, new_priority, int(new_active), existing.id),
            )
            if keywords is not None:
                conn.execute("DELETE FROM keywords WHERE rule_id = ?", (existing.id,))
                for kw in self._normalize_keywords(keywords):
                    conn.execute(
                        "INSERT OR IGNORE INTO keywords (rule_id, keyword) VALUES (?, ?)",
                        (existing.id, kw),
                    )

        return self.get_rule_by_name(rule_name)

    def set_rule_active(self, rule_name: str, is_active: bool) -> bool:
        """Enable or disable a rule by rule_name. Returns True if updated."""
        with self._db.connect() as conn:
            cursor = conn.execute(
                "UPDATE auto_reply_rules SET is_active = ? WHERE rule_name = ?",
                (int(is_active), rule_name.strip()),
            )
        return cursor.rowcount > 0

    def add_keyword(self, rule_name: str, keyword: str) -> bool:
        """Add a single keyword to an existing rule."""
        rule = self.get_rule_by_name(rule_name)
        cleaned = keyword.strip().lower()
        if rule is None or not cleaned:
            return False

        with self._db.connect() as conn:
            cursor = conn.execute(
                "INSERT OR IGNORE INTO keywords (rule_id, keyword) VALUES (?, ?)",
                (rule.id, cleaned),
            )
        return cursor.rowcount > 0

    def remove_keyword(self, rule_name: str, keyword: str) -> bool:
        """Remove a single keyword from an existing rule."""
        rule = self.get_rule_by_name(rule_name)
        cleaned = keyword.strip().lower()
        if rule is None or not cleaned:
            return False

        with self._db.connect() as conn:
            cursor = conn.execute(
                "DELETE FROM keywords WHERE rule_id = ? AND keyword = ?",
                (rule.id, cleaned),
            )
        return cursor.rowcount > 0

    def delete_rule(self, rule_name: str) -> bool:
        """Delete a rule (and cascade-delete its keywords). Returns True if deleted."""
        with self._db.connect() as conn:
            cursor = conn.execute(
                "DELETE FROM auto_reply_rules WHERE rule_name = ?",
                (rule_name.strip(),),
            )
        return cursor.rowcount > 0

    def seed_default_rules_from_json(self, json_path: str | Path) -> int:
        """Seed rules and default_response from a JSON file if rules table is empty.

        Returns the number of rules inserted (0 if table already had rules).
        """
        if self.list_rules():
            return 0

        path = Path(json_path)
        with path.open("r", encoding="utf-8") as fp:
            data = json.load(fp)

        default_response = data.get("default_response")
        if default_response:
            self.set_setting("default_response", str(default_response))

        inserted = 0
        for item in data.get("rules", []):
            self.create_rule(
                rule_name=str(item["rule_name"]),
                response_text=str(item["response_text"]),
                keywords=item.get("keywords", []),
                category=str(item.get("category", "umum")),
                priority=int(item.get("priority", 0)),
                is_active=bool(item.get("is_active", True)),
            )
            inserted += 1

        return inserted

    # ------------------------------------------------------------------
    # Conversations CRUD (FR-008)
    # ------------------------------------------------------------------

    def log_conversation(
        self,
        user_id: int,
        incoming_message: str,
        outgoing_message: str,
        *,
        status: str = "processed",
    ) -> ConversationRecord:
        """Persist a single user-bot conversation exchange."""
        with self._db.connect() as conn:
            cursor = conn.execute(
                """
                INSERT INTO conversations (user_id, incoming_message, outgoing_message, status)
                VALUES (?, ?, ?, ?)
                """,
                (user_id, incoming_message, outgoing_message, status),
            )
            conv_id = int(cursor.lastrowid)
            row = conn.execute(
                "SELECT * FROM conversations WHERE id = ?",
                (conv_id,),
            ).fetchone()
        return self._row_to_conversation(row)

    def get_user_conversations(
        self,
        user_id: int,
        *,
        limit: int = 20,
    ) -> list[ConversationRecord]:
        """Return recent conversation logs for a given internal user_id."""
        with self._db.connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM conversations
                WHERE user_id = ?
                ORDER BY id DESC
                LIMIT ?
                """,
                (user_id, limit),
            ).fetchall()
        return [self._row_to_conversation(row) for row in rows]

    def count_conversations(self) -> int:
        """Return total number of recorded conversation entries."""
        with self._db.connect() as conn:
            row = conn.execute("SELECT COUNT(*) AS total FROM conversations").fetchone()
        return int(row["total"])

    def get_recent_conversations(
        self,
        *,
        limit: int = 10,
    ) -> list[RecentConversationRecord]:
        """Return most recent conversations across all users with sender info."""
        with self._db.connect() as conn:
            rows = conn.execute(
                """
                SELECT
                    c.id,
                    u.telegram_id,
                    u.username,
                    u.first_name,
                    c.incoming_message,
                    c.outgoing_message,
                    c.status,
                    c.created_at,
                    COALESCE(s.mode, 'bot') AS session_mode
                FROM conversations c
                JOIN users u ON u.id = c.user_id
                LEFT JOIN user_sessions s ON s.user_id = u.telegram_id
                ORDER BY c.id DESC
                LIMIT ?
                """,
                (max(1, limit),),
            ).fetchall()

        return [
            RecentConversationRecord(
                id=int(row["id"]),
                telegram_id=int(row["telegram_id"]),
                username=row["username"],
                first_name=row["first_name"],
                incoming_message=str(row["incoming_message"]),
                outgoing_message=str(row["outgoing_message"]),
                status=str(row["status"]),
                created_at=str(row["created_at"]),
                session_mode=str(row["session_mode"]),
            )
            for row in rows
        ]

    # ------------------------------------------------------------------
    # Admin Users CRUD (FR-009)
    # ------------------------------------------------------------------

    def add_admin(self, telegram_id: int, *, role: str = "admin") -> AdminUserRecord:
        """Register or update a Telegram administrator."""
        with self._db.connect() as conn:
            conn.execute(
                """
                INSERT INTO admin_users (telegram_id, role)
                VALUES (?, ?)
                ON CONFLICT(telegram_id) DO UPDATE SET role = excluded.role
                """,
                (telegram_id, role.strip() or "admin"),
            )
            row = conn.execute(
                "SELECT * FROM admin_users WHERE telegram_id = ?",
                (telegram_id,),
            ).fetchone()
        return self._row_to_admin(row)

    def is_admin(self, telegram_id: int) -> bool:
        """Return True if telegram_id is registered in admin_users."""
        with self._db.connect() as conn:
            row = conn.execute(
                "SELECT 1 FROM admin_users WHERE telegram_id = ?",
                (telegram_id,),
            ).fetchone()
        return row is not None

    def list_admins(self) -> list[AdminUserRecord]:
        """Return all registered admin users."""
        with self._db.connect() as conn:
            rows = conn.execute("SELECT * FROM admin_users ORDER BY id ASC").fetchall()
        return [self._row_to_admin(row) for row in rows]

    def sync_admins_from_ids(self, admin_ids: Iterable[int]) -> int:
        """Ensure all Telegram IDs from configuration exist in admin_users."""
        count = 0
        for tid in admin_ids:
            self.add_admin(tid)
            count += 1
        return count

    # ------------------------------------------------------------------
    # System Settings CRUD
    # ------------------------------------------------------------------

    def set_setting(self, key: str, value: str) -> None:
        """Insert or update a key-value system setting."""
        with self._db.connect() as conn:
            conn.execute(
                """
                INSERT INTO system_settings (key, value)
                VALUES (?, ?)
                ON CONFLICT(key) DO UPDATE SET
                    value = excluded.value,
                    updated_at = datetime('now')
                """,
                (key.strip(), value),
            )

    def get_setting(self, key: str, default: str | None = None) -> str | None:
        """Retrieve a system setting value by key."""
        with self._db.connect() as conn:
            row = conn.execute(
                "SELECT value FROM system_settings WHERE key = ?",
                (key.strip(),),
            ).fetchone()
        return str(row["value"]) if row else default

    # ------------------------------------------------------------------
    # User Sessions CRUD (Guided Intake, Human Handoff, Fallback Cooldown)
    # ------------------------------------------------------------------

    def get_or_create_session(self, user_id: int) -> UserSessionRecord:
        """Fetch an existing user session or initialize a default bot/idle session."""
        with self._db.connect() as conn:
            conn.execute(
                """
                INSERT OR IGNORE INTO user_sessions (user_id)
                VALUES (?)
                """,
                (user_id,),
            )
            row = conn.execute(
                "SELECT * FROM user_sessions WHERE user_id = ?",
                (user_id,),
            ).fetchone()
        return self._row_to_session(row)

    def update_session(
        self,
        user_id: int,
        *,
        mode: str | None = None,
        current_step: str | None = None,
        draft_payload: dict[str, Any] | None = None,
        entry_source: str | None = None,
        last_fallback_at: str | None = None,
        clear_fallback_at: bool = False,
    ) -> UserSessionRecord:
        """Update selected fields on a user's session record."""
        existing = self.get_or_create_session(user_id)
        new_mode = mode if mode is not None else existing.mode
        new_step = current_step if current_step is not None else existing.current_step
        new_draft = draft_payload if draft_payload is not None else existing.draft_payload
        new_source = entry_source if entry_source is not None else existing.entry_source
        if clear_fallback_at:
            new_fallback = None
        elif last_fallback_at is not None:
            new_fallback = last_fallback_at
        else:
            new_fallback = existing.last_fallback_at

        with self._db.connect() as conn:
            conn.execute(
                """
                UPDATE user_sessions
                SET mode = ?,
                    current_step = ?,
                    draft_payload = ?,
                    entry_source = ?,
                    last_fallback_at = ?,
                    updated_at = datetime('now')
                WHERE user_id = ?
                """,
                (
                    new_mode,
                    new_step,
                    json.dumps(new_draft, ensure_ascii=False),
                    new_source,
                    new_fallback,
                    user_id,
                ),
            )
            row = conn.execute(
                "SELECT * FROM user_sessions WHERE user_id = ?",
                (user_id,),
            ).fetchone()
        return self._row_to_session(row)

    def set_user_mode(self, user_id: int, mode: str) -> UserSessionRecord:
        """Switch session mode between 'bot' and 'human_active'."""
        if mode not in {"bot", "human_active"}:
            raise ValueError(f"Mode sesi tidak valid: {mode}")
        return self.update_session(user_id, mode=mode)

    def reset_intake_step(self, user_id: int) -> UserSessionRecord:
        """Reset consultation intake wizard state back to idle with empty draft."""
        return self.update_session(user_id, current_step="idle", draft_payload={})

    # ------------------------------------------------------------------
    # Consultation Tickets CRUD
    # ------------------------------------------------------------------

    def create_ticket(
        self,
        *,
        user_id: int,
        username: str | None,
        full_name: str | None,
        segment: str,
        service_type: str,
        brief: str,
        contact_info: str,
        year: int | None = None,
    ) -> ConsultationTicketRecord:
        """Persist a new consultation ticket with a unique GD-YYYY-XXXX code."""
        ticket_year = year or datetime.now(timezone.utc).year
        prefix = f"GD-{ticket_year}-"

        with self._db.connect() as conn:
            count_row = conn.execute(
                "SELECT COUNT(*) AS cnt FROM consultation_tickets WHERE ticket_code LIKE ?",
                (f"{prefix}%",),
            ).fetchone()
            seq = int(count_row["cnt"]) + 1
            while True:
                ticket_code = f"{prefix}{seq:04d}"
                exists = conn.execute(
                    "SELECT 1 FROM consultation_tickets WHERE ticket_code = ?",
                    (ticket_code,),
                ).fetchone()
                if not exists:
                    break
                seq += 1

            cursor = conn.execute(
                """
                INSERT INTO consultation_tickets (
                    ticket_code, user_id, username, full_name,
                    segment, service_type, brief, contact_info, status
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'new')
                """,
                (
                    ticket_code,
                    user_id,
                    username,
                    full_name,
                    segment,
                    service_type,
                    brief,
                    contact_info,
                ),
            )
            ticket_id = int(cursor.lastrowid)
            row = conn.execute(
                "SELECT * FROM consultation_tickets WHERE id = ?",
                (ticket_id,),
            ).fetchone()
        return self._row_to_ticket(row)

    def get_ticket_by_code(self, ticket_code: str) -> ConsultationTicketRecord | None:
        """Fetch a consultation ticket by its unique GD-YYYY-XXXX code."""
        with self._db.connect() as conn:
            row = conn.execute(
                "SELECT * FROM consultation_tickets WHERE UPPER(ticket_code) = UPPER(?)",
                (ticket_code.strip(),),
            ).fetchone()
        return self._row_to_ticket(row) if row else None

    def get_latest_ticket_for_user(
        self, user_id: int
    ) -> ConsultationTicketRecord | None:
        """Fetch the most recent consultation ticket for a Telegram user."""
        with self._db.connect() as conn:
            row = conn.execute(
                """
                SELECT * FROM consultation_tickets
                WHERE user_id = ?
                ORDER BY id DESC
                LIMIT 1
                """,
                (user_id,),
            ).fetchone()
        return self._row_to_ticket(row) if row else None

    def list_tickets(
        self,
        *,
        status: str | None = None,
        limit: int = 10,
    ) -> list[ConsultationTicketRecord]:
        """List recent consultation tickets, optionally filtered by status."""
        params: list[Any] = []
        query = "SELECT * FROM consultation_tickets"
        if status:
            query += " WHERE status = ?"
            params.append(status.strip().lower())
        query += " ORDER BY id DESC LIMIT ?"
        params.append(max(1, limit))

        with self._db.connect() as conn:
            rows = conn.execute(query, params).fetchall()
        return [self._row_to_ticket(row) for row in rows]

    def update_ticket_status(
        self,
        ticket_code: str,
        status: str,
        *,
        admin_note: str | None = None,
    ) -> ConsultationTicketRecord | None:
        """Update the status (and optional admin_note) of a consultation ticket."""
        valid_statuses = {"new", "in_review", "replied", "closed"}
        normalized_status = status.strip().lower()
        if normalized_status not in valid_statuses:
            raise ValueError(f"Status tiket tidak valid: {status}")

        existing = self.get_ticket_by_code(ticket_code)
        if existing is None:
            return None

        new_note = admin_note if admin_note is not None else existing.admin_note
        with self._db.connect() as conn:
            conn.execute(
                """
                UPDATE consultation_tickets
                SET status = ?, admin_note = ?, updated_at = datetime('now')
                WHERE id = ?
                """,
                (normalized_status, new_note, existing.id),
            )
            row = conn.execute(
                "SELECT * FROM consultation_tickets WHERE id = ?",
                (existing.id,),
            ).fetchone()
        return self._row_to_ticket(row)

    def count_tickets(self, *, status: str | None = None) -> int:
        """Count total consultation tickets, optionally filtered by status."""
        with self._db.connect() as conn:
            if status:
                row = conn.execute(
                    "SELECT COUNT(*) AS total FROM consultation_tickets WHERE status = ?",
                    (status.strip().lower(),),
                ).fetchone()
            else:
                row = conn.execute(
                    "SELECT COUNT(*) AS total FROM consultation_tickets"
                ).fetchone()
        return int(row["total"])

    # ------------------------------------------------------------------
    # Admin Message Bridge CRUD (Reply-to-Notification Routing)
    # ------------------------------------------------------------------

    def save_bridge_message(
        self,
        *,
        admin_chat_id: int,
        admin_message_id: int,
        customer_user_id: int,
        ticket_code: str | None = None,
    ) -> AdminBridgeRecord:
        """Record a mapping between an admin notification message and a customer."""
        with self._db.connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO admin_message_bridge
                    (admin_chat_id, admin_message_id, customer_user_id, ticket_code)
                VALUES (?, ?, ?, ?)
                """,
                (admin_chat_id, admin_message_id, customer_user_id, ticket_code),
            )
            row = conn.execute(
                """
                SELECT * FROM admin_message_bridge
                WHERE admin_chat_id = ? AND admin_message_id = ?
                """,
                (admin_chat_id, admin_message_id),
            ).fetchone()
        return self._row_to_bridge(row)

    def lookup_bridge_message(
        self,
        *,
        admin_chat_id: int,
        admin_message_id: int,
    ) -> AdminBridgeRecord | None:
        """Find the customer mapped to a replied admin notification message."""
        with self._db.connect() as conn:
            row = conn.execute(
                """
                SELECT * FROM admin_message_bridge
                WHERE admin_chat_id = ? AND admin_message_id = ?
                """,
                (admin_chat_id, admin_message_id),
            ).fetchone()
        return self._row_to_bridge(row) if row else None

    # ------------------------------------------------------------------
    # Internal Helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _normalize_keywords(keywords: Iterable[str]) -> list[str]:
        seen: set[str] = set()
        result: list[str] = []
        for kw in keywords:
            cleaned = " ".join(str(kw).strip().lower().split())
            if cleaned and cleaned not in seen:
                seen.add(cleaned)
                result.append(cleaned)
        return result

    @staticmethod
    def _row_to_user(row) -> UserRecord:
        return UserRecord(
            id=int(row["id"]),
            telegram_id=int(row["telegram_id"]),
            username=row["username"],
            first_name=row["first_name"],
            last_name=row["last_name"],
            created_at=str(row["created_at"]),
            updated_at=str(row["updated_at"]),
        )

    @staticmethod
    def _row_to_rule(row, keywords: list[str]) -> RuleRecord:
        return RuleRecord(
            id=int(row["id"]),
            rule_name=str(row["rule_name"]),
            category=str(row["category"]),
            response_text=str(row["response_text"]),
            priority=int(row["priority"]),
            is_active=bool(row["is_active"]),
            keywords=tuple(keywords),
            created_at=str(row["created_at"]),
        )

    @staticmethod
    def _row_to_conversation(row) -> ConversationRecord:
        return ConversationRecord(
            id=int(row["id"]),
            user_id=int(row["user_id"]),
            incoming_message=str(row["incoming_message"]),
            outgoing_message=str(row["outgoing_message"]),
            status=str(row["status"]),
            created_at=str(row["created_at"]),
        )

    @staticmethod
    def _row_to_admin(row) -> AdminUserRecord:
        return AdminUserRecord(
            id=int(row["id"]),
            telegram_id=int(row["telegram_id"]),
            role=str(row["role"]),
            created_at=str(row["created_at"]),
        )

    @staticmethod
    def _row_to_session(row) -> UserSessionRecord:
        try:
            draft = json.loads(row["draft_payload"] or "{}")
            if not isinstance(draft, dict):
                draft = {}
        except (ValueError, TypeError):
            draft = {}
        return UserSessionRecord(
            user_id=int(row["user_id"]),
            mode=str(row["mode"]),
            current_step=str(row["current_step"]),
            draft_payload=draft,
            entry_source=str(row["entry_source"] or ""),
            last_fallback_at=row["last_fallback_at"],
            updated_at=str(row["updated_at"]),
        )

    @staticmethod
    def _row_to_ticket(row) -> ConsultationTicketRecord:
        return ConsultationTicketRecord(
            id=int(row["id"]),
            ticket_code=str(row["ticket_code"]),
            user_id=int(row["user_id"]),
            username=row["username"],
            full_name=row["full_name"],
            segment=str(row["segment"]),
            service_type=str(row["service_type"]),
            brief=str(row["brief"]),
            contact_info=str(row["contact_info"]),
            status=str(row["status"]),
            admin_note=str(row["admin_note"] or ""),
            created_at=str(row["created_at"]),
            updated_at=str(row["updated_at"]),
        )

    @staticmethod
    def _row_to_bridge(row) -> AdminBridgeRecord:
        return AdminBridgeRecord(
            id=int(row["id"]),
            admin_chat_id=int(row["admin_chat_id"]),
            admin_message_id=int(row["admin_message_id"]),
            customer_user_id=int(row["customer_user_id"]),
            ticket_code=row["ticket_code"],
            created_at=str(row["created_at"]),
        )
