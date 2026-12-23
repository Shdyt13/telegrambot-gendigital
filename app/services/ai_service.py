"""Optional AI integration and guarded knowledge base support (FR-010)."""

from __future__ import annotations

from abc import ABC, abstractmethod
from pathlib import Path

import httpx

from app.utils.logger import get_logger

logger = get_logger(__name__)


class BaseAIProvider(ABC):
    """Abstract interface for pluggable AI response providers."""

    @abstractmethod
    async def generate_reply(
        self,
        user_message: str,
        *,
        system_prompt: str,
    ) -> str | None:
        """Generate a contextual reply or return None if unavailable."""


class OpenAICompatibleAIProvider(BaseAIProvider):
    """Async client for any OpenAI-compatible Chat Completions endpoint."""

    def __init__(
        self,
        *,
        api_key: str,
        model: str = "gpt-4o-mini",
        base_url: str = "https://api.openai.com/v1",
        timeout_seconds: float = 15.0,
    ) -> None:
        self._api_key = api_key
        self._model = model
        self._base_url = base_url.rstrip("/")
        self._timeout_seconds = timeout_seconds

    async def generate_reply(
        self,
        user_message: str,
        *,
        system_prompt: str,
    ) -> str | None:
        url = f"{self._base_url}/chat/completions"
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
        }
        payload = {
            "model": self._model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_message},
            ],
            "temperature": 0.3,
            "max_tokens": 350,
        }

        async with httpx.AsyncClient(timeout=self._timeout_seconds) as client:
            response = await client.post(url, headers=headers, json=payload)
            response.raise_for_status()
            data = response.json()

        choices = data.get("choices") or []
        if not choices:
            return None
        content = choices[0].get("message", {}).get("content", "")
        cleaned = str(content).strip()
        return cleaned or None


class AIService:
    """Coordinates optional AI fallback responses with strict Gendigital.id guardrails."""

    BASE_SYSTEM_PROMPT = (
        "Anda adalah asisten resmi Gendigital.id — Solusi Aplikasi Digital. "
        "Gunakan Bahasa Indonesia yang ramah, sopan, singkat, rapi, dan natural untuk "
        "semua kalangan (pelaku usaha/UMKM, instansi pemerintah/swasta, mahasiswa/riset, "
        "komunitas, dan umum).\n"
        "ATURAN KETAT:\n"
        "1. Hanya gunakan fakta yang tercantum pada Knowledge Base di bawah ini.\n"
        "2. DILARANG mengarang harga, tarif, diskon, estimasi durasi pengerjaan pasti, "
        "garansi, atau nama klien yang tidak disebutkan di Knowledge Base.\n"
        "3. Jika pertanyaan menyangkut penawaran harga, kontrak, atau spesifikasi proyek khusus, "
        "arahkan pengguna untuk menekan tombol 'Mulai Konsultasi Gratis' atau 'Bicara dengan Tim'."
    )

    def __init__(
        self,
        *,
        enabled: bool = False,
        provider: BaseAIProvider | None = None,
        knowledge_base_text: str = "",
    ) -> None:
        self._enabled = bool(enabled and provider is not None)
        self._provider = provider
        self._knowledge_base_text = knowledge_base_text.strip()

    @classmethod
    def from_config(
        cls,
        *,
        enabled: bool,
        api_key: str = "",
        model: str = "gpt-4o-mini",
        base_url: str = "https://api.openai.com/v1",
        knowledge_base_path: str | Path | None = None,
    ) -> AIService:
        """Build an AIService from application configuration."""
        kb_text = ""
        if knowledge_base_path:
            kb_file = Path(knowledge_base_path)
            if kb_file.is_file():
                kb_text = kb_file.read_text(encoding="utf-8")

        if not enabled or not api_key.strip():
            return cls(enabled=False, provider=None, knowledge_base_text=kb_text)

        provider = OpenAICompatibleAIProvider(
            api_key=api_key.strip(),
            model=model,
            base_url=base_url,
        )
        return cls(enabled=True, provider=provider, knowledge_base_text=kb_text)

    @property
    def is_enabled(self) -> bool:
        """Return True if AI fallback is active and configured."""
        return self._enabled

    @property
    def knowledge_base_text(self) -> str:
        """Return loaded knowledge base text."""
        return self._knowledge_base_text

    def build_system_prompt(self) -> str:
        """Combine strict guardrails with official knowledge base content."""
        if not self._knowledge_base_text:
            return self.BASE_SYSTEM_PROMPT
        return (
            f"{self.BASE_SYSTEM_PROMPT}\n\n"
            f"Knowledge Base Resmi:\n{self._knowledge_base_text}"
        )

    async def generate_fallback_reply(self, user_message: str) -> str | None:
        """Request an AI reply safely; returns None if disabled or on error."""
        if not self._enabled or self._provider is None:
            return None

        try:
            return await self._provider.generate_reply(
                user_message,
                system_prompt=self.build_system_prompt(),
            )
        except Exception as exc:
            logger.error("Gagal menghasilkan respons AI, fallback ke default: %s", exc)
            return None
