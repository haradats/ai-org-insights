"""Configuration precedence: command-line flags, then environment, then a file."""

from __future__ import annotations

import os
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path

import yaml

from ai_org_insights.errors import ConfigError
from ai_org_insights.timeutil import parse_datetime, utcnow

OPENAI_DEFAULT_BASE = "https://api.openai.com"
XAI_DEFAULT_BASE = "https://management-api.x.ai"


@dataclass
class ProviderConfig:
    account_id: str | None = None
    api_key: str | None = None
    base_url: str = ""
    display_name: str | None = None
    key_from_file: bool = False

    @property
    def configured(self) -> bool:
        return bool(self.account_id and self.api_key)


@dataclass
class Settings:
    cache_dir: Path
    openai: ProviderConfig
    xai: ProviderConfig
    budget_usd: float | None = None
    openai_budget_usd: float | None = None
    xai_budget_usd: float | None = None
    spike_ratio: float = 2.0
    spike_min_usd: float = 1.0
    spike_window_days: int = 7
    pending_invite_days: int = 7
    unused_key_days: int = 90
    expiring_key_days: int = 14
    webhook_url: str | None = None
    metadata_path: Path | None = None
    http_timeout: int = 30
    demo: bool = False
    config_path: Path | None = None
    now: datetime | None = None

    def clock(self) -> datetime:
        if self.now is not None:
            return self.now
        return utcnow()


def load_settings(
    *,
    config: str | None = None,
    cache_dir: str | None = None,
    demo: bool = False,
    budget: float | None = None,
    openai_budget: float | None = None,
    xai_budget: float | None = None,
    spike_ratio: float | None = None,
    spike_min_usd: float | None = None,
    spike_window_days: int | None = None,
    metadata: str | None = None,
    webhook_url: str | None = None,
) -> Settings:
    file_path = _resolve_config_path(config)
    file_data = _read_config(file_path) if file_path else {}
    budgets = file_data.get("budgets") if isinstance(file_data.get("budgets"), dict) else {}
    openai_file = file_data.get("openai") if isinstance(file_data.get("openai"), dict) else {}
    xai_file = file_data.get("xai") if isinstance(file_data.get("xai"), dict) else {}

    openai_key, openai_key_file = _secret(
        "OPENAI_ADMIN_KEY",
        openai_file.get("admin_key"),
    )
    xai_key, xai_key_file = _secret(
        "XAI_MANAGEMENT_KEY",
        xai_file.get("management_key"),
    )
    settings = Settings(
        cache_dir=Path(
            cache_dir or os.getenv("AOI_CACHE_DIR") or file_data.get("cache_dir") or ".aoi-cache"
        ).expanduser(),
        openai=ProviderConfig(
            account_id=_first(os.getenv("OPENAI_ORG_ID"), openai_file.get("org_id")),
            api_key=openai_key,
            base_url=_first(os.getenv("AOI_OPENAI_BASE_URL"), openai_file.get("base_url"))
            or OPENAI_DEFAULT_BASE,
            key_from_file=openai_key_file,
        ),
        xai=ProviderConfig(
            account_id=_first(os.getenv("XAI_TEAM_ID"), xai_file.get("team_id")),
            api_key=xai_key,
            base_url=_first(os.getenv("AOI_XAI_BASE_URL"), xai_file.get("base_url")) or XAI_DEFAULT_BASE,
            display_name=_first(os.getenv("XAI_TEAM_NAME"), xai_file.get("team_name")),
            key_from_file=xai_key_file,
        ),
        budget_usd=_float_first(budget, os.getenv("AOI_BUDGET_USD"), budgets.get("combined_usd")),
        openai_budget_usd=_float_first(
            openai_budget,
            os.getenv("AOI_OPENAI_BUDGET_USD"),
            budgets.get("openai_usd"),
        ),
        xai_budget_usd=_float_first(
            xai_budget,
            os.getenv("AOI_XAI_BUDGET_USD"),
            budgets.get("xai_usd"),
        ),
        spike_ratio=_or_default(
            _float_first(spike_ratio, os.getenv("AOI_SPIKE_RATIO"), file_data.get("spike_ratio")),
            2.0,
        ),
        spike_min_usd=_or_default(
            _float_first(
                spike_min_usd,
                os.getenv("AOI_SPIKE_MIN_USD"),
                file_data.get("spike_min_usd"),
            ),
            1.0,
        ),
        spike_window_days=int(
            _first(spike_window_days, os.getenv("AOI_SPIKE_WINDOW_DAYS"), file_data.get("spike_window_days"))
            or 7
        ),
        pending_invite_days=int(
            _first(os.getenv("AOI_PENDING_INVITE_DAYS"), file_data.get("pending_invite_days")) or 7
        ),
        unused_key_days=int(_first(os.getenv("AOI_UNUSED_KEY_DAYS"), file_data.get("unused_key_days")) or 90),
        expiring_key_days=int(
            _first(os.getenv("AOI_EXPIRING_KEY_DAYS"), file_data.get("expiring_key_days")) or 14
        ),
        webhook_url=_first(webhook_url, os.getenv("AOI_WEBHOOK_URL"), file_data.get("webhook_url")),
        metadata_path=_path(_first(metadata, os.getenv("AOI_METADATA"), file_data.get("metadata"))),
        http_timeout=int(_first(os.getenv("AOI_HTTP_TIMEOUT"), file_data.get("http_timeout")) or 30),
        demo=demo or _truthy(os.getenv("AOI_DEMO")),
        config_path=file_path,
    )
    if settings.spike_ratio <= 0:
        raise ConfigError("spike_ratio must be greater than 0")
    if settings.spike_window_days < 1:
        raise ConfigError("spike_window_days must be at least 1")
    if settings.http_timeout < 1:
        raise ConfigError("http_timeout must be at least 1")
    fixed_now = os.getenv("AOI_NOW")
    if fixed_now and fixed_now.strip():
        settings = replace(settings, now=parse_datetime(fixed_now.strip()))
    return settings


def mask_secret(value: str | None) -> str:
    if not value:
        return "(not set)"
    tail = value[-4:] if len(value) >= 4 else value
    return f"...{tail}"


def _resolve_config_path(explicit: str | None) -> Path | None:
    if explicit:
        path = Path(explicit).expanduser()
        if not path.is_file():
            raise ConfigError(f"config file not found: {path}")
        return path
    env = os.getenv("AOI_CONFIG")
    if env:
        path = Path(env).expanduser()
        if not path.is_file():
            raise ConfigError(f"config file not found: {path}")
        return path
    for candidate in (
        Path("aoi.yaml"),
        Path("ai-org-insights.yaml"),
        Path.home() / ".config" / "ai-org-insights" / "config.yaml",
    ):
        if candidate.is_file():
            return candidate
    return None


def _read_config(path: Path) -> dict:
    try:
        loaded = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise ConfigError(f"could not parse {path}: {exc}") from exc
    if loaded is None:
        return {}
    if not isinstance(loaded, dict):
        raise ConfigError(f"config file must be a mapping: {path}")
    return loaded


def _secret(env_name: str, file_value: object) -> tuple[str | None, bool]:
    env_value = os.getenv(env_name)
    if env_value and env_value.strip():
        return env_value.strip(), False
    if isinstance(file_value, str) and file_value.strip():
        return file_value.strip(), True
    return None, False


def _first(*values: object) -> str | None:
    for value in values:
        if value is None:
            continue
        text = str(value).strip()
        if text:
            return text
    return None


def _or_default(value: float | None, default: float) -> float:
    return default if value is None else value


def _float_first(*values: object) -> float | None:
    text = _first(*values)
    if text is None:
        return None
    try:
        return float(text)
    except ValueError as exc:
        raise ConfigError(f"expected a number, got {text!r}") from exc


def _path(value: str | None) -> Path | None:
    if not value:
        return None
    return Path(value).expanduser()


def _truthy(value: str | None) -> bool:
    return str(value or "").strip().lower() in {"1", "true", "yes", "on"}
