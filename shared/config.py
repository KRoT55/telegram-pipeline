"""Settings loaded from `.env` in the project root."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent
MB = 1024 * 1024

load_dotenv(PROJECT_ROOT / ".env")


class ConfigError(RuntimeError):
    """Raised when `.env` is missing a required value or has an invalid one."""


def _str(name: str, default: str = "", *, required: bool = False) -> str:
    value = os.getenv(name, "").strip()
    if value:
        return value
    if required:
        raise ConfigError(f"Variable {name} is not set in .env")
    return default


def _int(name: str, default: int) -> int:
    raw = _str(name)
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError as exc:
        raise ConfigError(f"{name} must be an integer, got: {raw!r}") from exc


def _float(name: str, default: float) -> float:
    raw = _str(name)
    if not raw:
        return default
    try:
        return float(raw)
    except ValueError as exc:
        raise ConfigError(f"{name} must be a number, got: {raw!r}") from exc


def _path(name: str, default: str) -> Path:
    path = Path(_str(name, default)).expanduser()
    return path if path.is_absolute() else (PROJECT_ROOT / path).resolve()


def _optional_path(name: str) -> Path | None:
    return _path(name, "") if _str(name) else None


def _user_ids(name: str) -> frozenset[int]:
    raw = _str(name)
    try:
        return frozenset(int(part) for part in re.split(r"[\s,;]+", raw) if part)
    except ValueError as exc:
        raise ConfigError(f"{name}: expected a comma-separated list of numeric IDs") from exc


def _bool(name: str, default: bool = False) -> bool:
    raw = _str(name)
    if not raw:
        return default
    return raw.lower() in {"1", "true", "yes", "on"}


def _chat_id(name: str, *, required: bool) -> int | str | None:
    raw = _str(name, required=required)
    if not raw:
        return None
    return int(raw) if re.fullmatch(r"-?\d+", raw) else raw


def _common() -> dict:
    return {
        "downloads_dir": _path("DOWNLOADS_DIR", "downloads"),
        "logs_dir": _path("LOGS_DIR", "logs"),
        "log_level": _str("LOG_LEVEL", "INFO").upper(),
        "max_file_bytes": max(0, _int("MAX_FILE_MB", 50)) * MB,
    }


@dataclass(frozen=True)
class DownloaderConfig:
    token: str
    downloads_dir: Path
    logs_dir: Path
    log_level: str
    max_file_bytes: int  # 0 = no limit
    allowed_user_ids: frozenset[int]  # empty = everyone
    max_parallel: int
    http_timeout: float
    ytdlp_format: str
    ytdlp_cookies: Path | None
    allow_private_urls: bool  # False = block loopback/LAN (SSRF)

    @classmethod
    def from_env(cls) -> DownloaderConfig:
        return cls(
            token=_str("DOWNLOADER_BOT_TOKEN", required=True),
            allowed_user_ids=_user_ids("ALLOWED_USER_IDS"),
            max_parallel=max(1, _int("MAX_PARALLEL_DOWNLOADS", 2)),
            http_timeout=_float("HTTP_TIMEOUT_SECONDS", 60.0),
            ytdlp_format=_str("YTDLP_FORMAT"),
            ytdlp_cookies=_optional_path("YTDLP_COOKIES_FILE"),
            allow_private_urls=_bool("ALLOW_PRIVATE_URLS", False),
            **_common(),
        )


@dataclass(frozen=True)
class PublisherConfig:
    token: str
    downloads_dir: Path
    logs_dir: Path
    log_level: str
    max_file_bytes: int  # Bot API upload limit
    chat_id: int | str
    admin_chat_id: int | str | None
    poll_interval: float
    stable_seconds: float
    max_attempts: int
    upload_timeout: int
    caption_template: str

    @classmethod
    def from_env(cls) -> PublisherConfig:
        common = _common()
        if not common["max_file_bytes"]:
            common["max_file_bytes"] = 50 * MB
        return cls(
            token=_str("PUBLISHER_BOT_TOKEN", required=True),
            chat_id=_chat_id("PUBLISH_CHAT_ID", required=True),
            admin_chat_id=_chat_id("ADMIN_CHAT_ID", required=False),
            poll_interval=max(0.5, _float("POLL_INTERVAL_SECONDS", 3.0)),
            stable_seconds=max(0.0, _float("STABLE_SECONDS", 5.0)),
            max_attempts=max(1, _int("MAX_UPLOAD_ATTEMPTS", 5)),
            upload_timeout=max(30, _int("UPLOAD_TIMEOUT_SECONDS", 600)),
            caption_template=_str("PUBLISH_CAPTION"),
            **common,
        )
