"""Unit tests for Phase 3 AutoReplyEngine (keywords, categories, priority, fallback)."""

from __future__ import annotations

from app.services.auto_reply import (
    DEFAULT_FALLBACK_RESPONSE,
    AutoReplyEngine,
    AutoReplyRule,
)


def test_default_rules_json_has_at_least_five_categories() -> None:
    """MVP Success Criteria: Bot must recognize at least 5 keyword categories."""
    engine = AutoReplyEngine.from_json_file()
    active_categories = {rule.category for rule in engine.rules if rule.is_active}

    assert len(active_categories) >= 5


def test_tc003_greeting_keyword_case_insensitive() -> None:
    """TC-003: 'Halo' and variations match greeting regardless of letter case."""
    engine = AutoReplyEngine.from_json_file()

    for text in ("Halo", "HALO", "hai admin?", "Selamat Pagi!"):
        result = engine.match(text)
        assert result.matched is True
        if "admin" not in text.lower():
            assert result.rule_name == "greeting"
            assert "Halo juga" in result.response_text


def test_tc004_pricing_keyword_and_multiple_keywords() -> None:
    """TC-004: Multiple pricing keywords map to the pricing response."""
    engine = AutoReplyEngine.from_json_file()

    for text in ("Berapa harga paket ini?", "Bisa minta pricelist?", "Tarif jasa?"):
        result = engine.match(text)
        assert result.matched is True
        assert result.rule_name == "pricing"
        assert "biaya" in result.response_text.lower() or "konsultasi" in result.response_text.lower()


def test_tc005_unknown_message_returns_default_fallback() -> None:
    """TC-005: Unrecognized message returns FR-006 default response."""
    engine = AutoReplyEngine.from_json_file()
    result = engine.match("Cuaca hari ini cerah sekali ya")

    assert result.matched is False
    assert result.rule_name is None
    assert result.response_text == DEFAULT_FALLBACK_RESPONSE


def test_priority_resolves_multiple_matching_rules() -> None:
    """When greeting and pricing both match, higher-priority pricing rule wins."""
    engine = AutoReplyEngine.from_json_file()
    result = engine.match("Halo, berapa harga produk ini?")

    assert result.matched is True
    assert result.rule_name == "pricing"


def test_inactive_rule_is_ignored() -> None:
    """Inactive rules must not match even if their keyword is present."""
    engine = AutoReplyEngine(
        rules=[
            AutoReplyRule(
                rule_name="promo",
                category="promo",
                keywords=("diskon",),
                response_text="Diskon 50%!",
                priority=100,
                is_active=False,
            )
        ]
    )
    result = engine.match("Ada diskon hari ini?")

    assert result.matched is False
    assert result.response_text == DEFAULT_FALLBACK_RESPONSE


def test_no_false_positive_substring_match() -> None:
    """Short keyword 'hi' must not match inside 'hubungi' or 'terima kasih'."""
    engine = AutoReplyEngine(
        rules=[
            AutoReplyRule(
                rule_name="greeting",
                category="sapaan",
                keywords=("hi",),
                response_text="Hi there!",
                priority=50,
            )
        ]
    )

    assert engine.match("hi").matched is True
    assert engine.match("hi! apa kabar").matched is True
    assert engine.match("terima kasih banyak").matched is False
    assert engine.match("mohon hubungi saya").matched is False


def test_tie_breaker_prefers_longer_keyword() -> None:
    """If two rules have equal priority, the longer/more specific keyword wins."""
    engine = AutoReplyEngine(
        rules=[
            AutoReplyRule(
                rule_name="general_order",
                category="order",
                keywords=("order",),
                response_text="General order",
                priority=80,
            ),
            AutoReplyRule(
                rule_name="specific_order",
                category="order",
                keywords=("cara order",),
                response_text="Specific order guide",
                priority=80,
            ),
        ]
    )

    result = engine.match("Bagaimana cara order barang ini?")
    assert result.matched is True
    assert result.rule_name == "specific_order"
    assert result.response_text == "Specific order guide"
