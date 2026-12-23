"""Rule-based Auto Reply Engine with keyword detection, categories, and priority."""

from __future__ import annotations

import json
import re
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from app.database.models import DatabaseRepository

DEFAULT_RULES_PATH = Path(__file__).resolve().parent.parent / "config" / "rules.json"

DEFAULT_FALLBACK_RESPONSE = (
    "Terima kasih atas pesan Anda. Saat ini saya belum menemukan jawaban otomatis "
    "yang pas untuk pertanyaan tersebut.\n\n"
    "Silakan pilih menu di bawah ini untuk melihat layanan kami, memulai konsultasi "
    "gratis, atau terhubung langsung dengan tim Gendigital.id."
)


@dataclass(frozen=True)
class AutoReplyRule:
    """Represents a single keyword-based auto-reply rule."""

    rule_name: str
    category: str
    keywords: tuple[str, ...]
    response_text: str
    priority: int = 0
    is_active: bool = True


@dataclass(frozen=True)
class MatchResult:
    """Result returned by AutoReplyEngine when evaluating a text message."""

    response_text: str
    matched: bool
    rule_name: str | None = None
    category: str | None = None
    matched_keyword: str | None = None


def _normalize_text(text: str) -> str:
    """Normalize text for case-insensitive matching with collapsed whitespace."""
    return " ".join(text.strip().lower().split())


def _keyword_matches(normalized_text: str, keyword: str) -> bool:
    """Check whether a normalized keyword appears as a whole word/phrase in text."""
    normalized_keyword = _normalize_text(keyword)
    if not normalized_keyword:
        return False

    pattern = rf"(?<!\w){re.escape(normalized_keyword)}(?!\w)"
    return re.search(pattern, normalized_text) is not None


class AutoReplyEngine:
    """Matches incoming messages against prioritized keyword rules."""

    def __init__(
        self,
        rules: Iterable[AutoReplyRule],
        default_response: str = DEFAULT_FALLBACK_RESPONSE,
    ) -> None:
        self._rules: tuple[AutoReplyRule, ...] = tuple(rules)
        self._default_response = default_response

    @classmethod
    def from_json_file(cls, path: str | Path = DEFAULT_RULES_PATH) -> AutoReplyEngine:
        """Load rules and default fallback response from a JSON configuration file."""
        config_path = Path(path)
        with config_path.open("r", encoding="utf-8") as fp:
            data = json.load(fp)

        default_response = data.get("default_response", DEFAULT_FALLBACK_RESPONSE)
        raw_rules = data.get("rules", [])

        rules = [
            AutoReplyRule(
                rule_name=str(item["rule_name"]),
                category=str(item.get("category", "umum")),
                keywords=tuple(str(kw) for kw in item.get("keywords", [])),
                response_text=str(item["response_text"]),
                priority=int(item.get("priority", 0)),
                is_active=bool(item.get("is_active", True)),
            )
            for item in raw_rules
        ]
        return cls(rules=rules, default_response=default_response)

    @classmethod
    def from_repository(cls, repository: DatabaseRepository) -> AutoReplyEngine:
        """Load rules and default fallback response from a DatabaseRepository."""
        default_response = (
            repository.get_setting("default_response") or DEFAULT_FALLBACK_RESPONSE
        )
        rules = [
            AutoReplyRule(
                rule_name=rec.rule_name,
                category=rec.category,
                keywords=rec.keywords,
                response_text=rec.response_text,
                priority=rec.priority,
                is_active=rec.is_active,
            )
            for rec in repository.list_rules(active_only=False)
        ]
        return cls(rules=rules, default_response=default_response)

    def reload_from_repository(self, repository: DatabaseRepository) -> None:
        """Refresh in-memory rules and fallback response from the database."""
        refreshed = self.from_repository(repository)
        self._rules = refreshed.rules
        self._default_response = refreshed.default_response

    @property
    def rules(self) -> tuple[AutoReplyRule, ...]:
        """Return configured rules."""
        return self._rules

    @property
    def default_response(self) -> str:
        """Return fallback response when no rule matches."""
        return self._default_response

    def match(self, text: str) -> MatchResult:
        """Find the highest-priority active rule matching the given text."""
        normalized_text = _normalize_text(text)
        if not normalized_text:
            return MatchResult(
                response_text=self._default_response,
                matched=False,
            )

        candidates: list[tuple[int, int, AutoReplyRule, str]] = []
        for rule in self._rules:
            if not rule.is_active:
                continue

            matched_keywords = [
                kw for kw in rule.keywords if _keyword_matches(normalized_text, kw)
            ]
            if matched_keywords:
                # Prefer the longest matched keyword within the same rule
                best_keyword = max(matched_keywords, key=lambda kw: len(kw.strip()))
                candidates.append(
                    (rule.priority, len(best_keyword.strip()), rule, best_keyword)
                )

        if not candidates:
            return MatchResult(
                response_text=self._default_response,
                matched=False,
            )

        # Highest priority wins; longer/more specific keyword breaks ties
        candidates.sort(key=lambda item: (item[0], item[1]), reverse=True)
        _, _, best_rule, best_keyword = candidates[0]

        return MatchResult(
            response_text=best_rule.response_text,
            matched=True,
            rule_name=best_rule.rule_name,
            category=best_rule.category,
            matched_keyword=best_keyword,
        )
