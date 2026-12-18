# SPDX-License-Identifier: GPL-2.0-or-later
"""
Multi-Provider AI Profile Management, Secret Redaction, and Endpoint Validation for Q-Copilot.
"""

from __future__ import annotations

import logging

import ipaddress
import re
import urllib.parse
import uuid
from dataclasses import asdict, dataclass
from typing import Any

from .compat import is_local_host

_KEY_PATTERNS = (
    re.compile(r"\bsk-or-v1-[A-Za-z0-9_-]{12,}\b"),
    re.compile(r"\bsk-(?:proj-|live-|test-)?[A-Za-z0-9_-]{16,}\b"),
    re.compile(r"\bAIza[0-9A-Za-z_-]{20,}\b"),
    re.compile(r"\bgsk_[A-Za-z0-9_-]{16,}\b"),
)
_SENSITIVE_NAME_WORDS = (r"password|passwd|pwd|passphrase|sslpassword|token|access_token|refresh_token|id_token|auth_token|"
                 r"apikey|api_key|key|secret|client_secret|secret_key|access_key")
# name=value and name: value, the value bare or in quotes (QGIS writes password='x')
_NAMED_SECRET_RE = re.compile(r"(?i)(?<![\w-])(" + _SENSITIVE_NAME_WORDS + r")(\s*[=:]\s*)('[^']*'|\"[^\"]*\"|[^\s&;'\",]+)")
_BEARER_RE = re.compile(r"(?i)\b(bearer|basic)\s+[A-Za-z0-9._~+/=-]{6,}")
_URL_PASSWORD_RE = re.compile(r"(?i)\b([a-z][a-z0-9+.-]*://[^/:@\s]+):([^@/\s]+)@")

_BLOCKED_METADATA_HOSTNAMES = frozenset({
    "metadata.google.internal",
    "metadata.goog",
})


def scrub_secrets(text: str) -> str:
    """Redacts API keys, Bearer tokens, and URI passwords from logs and tool payloads."""
    out = str(text or "")
    if not out:
        return ""
    for rx in _KEY_PATTERNS:
        out = rx.sub("[REDACTED_KEY]", out)
    out = _URL_PASSWORD_RE.sub(r"\1:***@", out)
    out = _BEARER_RE.sub(r"\1 ***", out)
    return _NAMED_SECRET_RE.sub(r"\1\2***", out)


_SECRET_KEYS = frozenset({"api_key", "apikey", "password", "passwd", "pwd", "token", "access_token", "refresh_token",
                          "secret", "client_secret", "authorization"})


def scrub_payload(value: Any) -> Any:
    """Recursively scrubs secrets from nested dicts/lists/strings."""
    if isinstance(value, str):
        return scrub_secrets(value)
    if isinstance(value, dict):
        return {
            k: ("***" if str(k).lower() in _SECRET_KEYS else scrub_payload(v))
            for k, v in value.items()
        }
    if isinstance(value, (list, tuple)):
        return [scrub_payload(v) for v in value]
    return value


def validate_base_url(base_url: str) -> str | None:
    """
    Validates an OpenAI-compatible API endpoint URL.
    Allows public HTTPS endpoints and HTTP/HTTPS localhost or private LAN servers (Ollama, vLLM, LM Studio),
    while strictly blocking link-local / cloud metadata SSRF addresses via `ipaddress.is_link_local`.
    Plain http is refused for internet addresses: the API key and the chat would travel unencrypted.
    """
    raw = str(base_url or "").strip()
    if not raw:
        return "Base URL cannot be empty."
    try:
        parsed = urllib.parse.urlsplit(raw)
    except ValueError as exc:
        return f"Invalid Base URL: {exc}"
    if parsed.scheme.lower() not in ("http", "https"):
        return "Base URL must use http or https."
    host = (parsed.hostname or "").strip("[]").lower()
    if not host:
        return "Base URL has no hostname."
    if host in _BLOCKED_METADATA_HOSTNAMES:
        return "Cloud metadata hostnames are blocked for security."
    try:
        ip = ipaddress.ip_address(host)
        if ip.is_link_local or str(ip) == "100.100.100.200":
            return "Link-local / cloud metadata IP addresses are blocked for security."
    except ValueError:
        logging.getLogger("q_copilot").debug("Base URL host %s is a name, not an IP address", host)
    if parsed.scheme.lower() == "http" and not is_local_host(host):
        return ("Use https:// for an internet address: with http:// the API key and the chat would travel unencrypted. "
                "http:// is only allowed for this computer and the local network.")
    return None


@dataclass
class ProviderProfile:
    id: str
    name: str
    provider_kind: str = "openrouter"  # openrouter | gemini | openai | local | custom
    base_url: str = ""
    api_key: str = ""
    model: str = "google/gemini-2.5-flash"
    supports_vision: bool = True
    supports_tools: bool = True
    temperature: float | None = None  # None: not sent, the provider's default applies (some models accept no other)
    max_tokens: int = 0  # 0: not sent
    key_stored: bool = False  # the key is in QGIS Authentication; `api_key` is filled only when it is needed

    def __post_init__(self) -> None:
        if not self.base_url:
            self.base_url = "https://openrouter.ai/api/v1"

    @property
    def requires_api_key(self) -> bool:
        if self.provider_kind == "local":
            return False
        host = (urllib.parse.urlsplit(self.base_url).hostname or "").lower()
        return host not in ("localhost", "127.0.0.1", "::1")

    @property
    def is_ready(self) -> bool:
        if validate_base_url(self.base_url) is not None:
            return False
        if not str(self.model or "").strip():
            return False
        if self.requires_api_key and not (str(self.api_key or "").strip() or self.key_stored):
            return False
        return True

    @property
    def chat_completions_url(self) -> str:
        b = self.base_url.rstrip("/")
        return b if b.endswith("/chat/completions") else f"{b}/chat/completions"

    @property
    def models_url(self) -> str:
        b = self.base_url.rstrip("/")
        if b.endswith("/chat/completions"):
            b = b[: -len("/chat/completions")]
        return f"{b}/models"

    def build_headers(self) -> dict[str, str]:
        headers = {
            "Content-Type": "application/json",
            "Accept": "text/event-stream, application/json",
            "User-Agent": "QCopilot-QGIS/1.0",
        }
        key = str(self.api_key or "").strip()
        if key:
            headers["Authorization"] = f"Bearer {key}"
        if self.provider_kind == "openrouter" or "openrouter.ai" in self.base_url.lower():
            headers["X-Title"] = "Q-Copilot for QGIS"
        return headers

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> ProviderProfile:
        return cls(
            id=str(raw.get("id") or f"prof-{uuid.uuid4().hex[:8]}"),
            name=str(raw.get("name") or "Custom Profile").strip(),
            provider_kind=str(raw.get("provider_kind") or "custom").strip().lower(),
            base_url=str(raw.get("base_url") or "").strip(),
            api_key=str(raw.get("api_key") or "").strip(),
            model=str(raw.get("model") or "").strip(),
            supports_vision=bool(raw.get("supports_vision", True)),
            supports_tools=bool(raw.get("supports_tools", True)),
            temperature=_optional_float(raw.get("temperature")),
            max_tokens=int(raw.get("max_tokens", 0) or 0),
            key_stored=bool(raw.get("key_stored", False)),
        )


def _optional_float(value: Any) -> float | None:
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def default_provider_profiles() -> list[ProviderProfile]:
    https = "https://"
    http = "http://"
    return [
        ProviderProfile(
            id="openrouter-default",
            name="OpenRouter",
            provider_kind="openrouter",
            base_url=f"{https}openrouter.ai/api/v1",
            model="google/gemini-2.5-flash",
            supports_vision=True,
            supports_tools=True,
        ),
        ProviderProfile(
            id="gemini-openai",
            name="Google Gemini (OpenAI API)",
            provider_kind="gemini",
            base_url=f"{https}generativelanguage.googleapis.com/v1beta/openai",
            model="gemini-2.5-flash",
            supports_vision=True,
            supports_tools=True,
        ),
        ProviderProfile(
            id="openai-direct",
            name="OpenAI",
            provider_kind="openai",
            base_url=f"{https}api.openai.com/v1",
            model="gpt-4.1-mini",
            supports_vision=True,
            supports_tools=True,
        ),
        ProviderProfile(
            id="local-ollama",
            name="Local Ollama / vLLM",
            provider_kind="local",
            base_url=f"{http}127.0.0.1:11434/v1",
            model="qwen2.5-coder:7b",
            supports_vision=False,
            supports_tools=True,
        ),
    ]
