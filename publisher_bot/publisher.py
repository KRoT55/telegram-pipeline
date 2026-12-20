"""Upload ready files to the channel, delete on success, quarantine on permanent failure."""

from __future__ import annotations

import asyncio
import logging
import time
from datetime import datetime
from pathlib import Path

from aiogram import Bot
from aiogram.exceptions import (
    TelegramBadRequest,
    TelegramEntityTooLarge,
    TelegramForbiddenError,
    TelegramNotFound,
    TelegramRetryAfter,
    TelegramUnauthorizedError,
)
from aiogram.types import FSInputFile

from shared.config import MB, PublisherConfig
from shared.files import FAILED_DIR_NAME, human_size, unique_destination

from .watcher import StabilityTracker, list_candidates

log = logging.getLogger(__name__)

PHOTO_LIMIT = 10 * MB
CAPTION_LIMIT = 1024
CONFIG_ERROR_PAUSE = 60.0
MAX_BACKOFF = 600.0

VIDEO_EXT = frozenset({".mp4", ".m4v"})
PHOTO_EXT = frozenset({".jpg", ".jpeg", ".png", ".webp"})
ANIMATION_EXT = frozenset({".gif"})
AUDIO_EXT = frozenset({".mp3", ".m4a"})


class PermanentError(Exception):
    """The file itself can never be published; move it to quarantine."""


class ChatConfigError(Exception):
    """Bot/channel misconfiguration; not the file's fault, keep it and wait."""


def media_kind(path: Path, size: int) -> str:
    ext = path.suffix.lower()
    if ext in VIDEO_EXT:
        return "video"
    if ext in PHOTO_EXT and size <= PHOTO_LIMIT:
        return "photo"
    if ext in ANIMATION_EXT:
        return "animation"
    if ext in AUDIO_EXT:
        return "audio"
    return "document"


_CHAT_PROBLEM_MARKERS = (
    "chat not found", "not enough rights", "chat_write_forbidden", "have no rights",
    "need administrator rights", "chat_admin_required", "peer_id_invalid",
)


def is_chat_problem(message: str) -> bool:
    """400 Bad Request errors that are about the channel/bot setup, not about the file."""
    lower = message.lower()
    return any(marker in lower for marker in _CHAT_PROBLEM_MARKERS)


def render_caption(template: str, path: Path) -> str | None:
    if not template:
        return None
    try:
        caption = template.format(name=path.name, stem=path.stem)
    except (KeyError, IndexError, ValueError):
        caption = template
    return caption[:CAPTION_LIMIT] or None


class Publisher:
    def __init__(self, cfg: PublisherConfig, bot: Bot) -> None:
        self.cfg = cfg
        self.bot = bot
        self.tracker = StabilityTracker(cfg.stable_seconds)
        self.failed_dir = cfg.downloads_dir / FAILED_DIR_NAME
        self._attempts: dict[Path, int] = {}
        self._not_before: dict[Path, float] = {}
        # path -> ((size, mtime_ns), quarantine reason or None for "already published")
        self._stuck: dict[Path, tuple[tuple[int, int], str | None]] = {}

    async def run_forever(self) -> None:
        log.info(
            "Publisher watching %s (poll %.1f s, stability %.1f s) -> chat %s",
            self.cfg.downloads_dir, self.cfg.poll_interval, self.cfg.stable_seconds, self.cfg.chat_id,
        )
        while True:
            try:
                await self.tick()
            except ChatConfigError as exc:
                log.error("%s. Retry in %.0f s.", exc, CONFIG_ERROR_PAUSE)
                await asyncio.sleep(CONFIG_ERROR_PAUSE)
            except Exception:
                log.exception("Error in the publish loop")
            await asyncio.sleep(self.cfg.poll_interval)

    async def tick(self) -> None:
        for path in self.tracker.ready(list_candidates(self.cfg.downloads_dir)):
            if time.monotonic() < self._not_before.get(path, 0.0):
                continue
            if self._retry_stuck(path):
                continue
            await self.process(path)

    async def process(self, path: Path) -> None:
        try:
            size = path.stat().st_size
        except FileNotFoundError:
            return

        if size == 0:
            await self._quarantine(path, "empty file (0 bytes)")
            return
        if size > self.cfg.max_file_bytes:
            await self._quarantine(
                path,
                f"{human_size(size)} is over the Bot API limit "
                f"({self.cfg.max_file_bytes // MB} MB)",
            )
            return

        log.info("Publishing %s (%s)", path.name, human_size(size))
        try:
            await self._send(path, size)
        except TelegramRetryAfter as exc:
            log.warning("Flood control: waiting %s s", exc.retry_after)
            self._not_before[path] = time.monotonic() + exc.retry_after
            return
        except (TelegramUnauthorizedError, TelegramForbiddenError, TelegramNotFound) as exc:
            raise ChatConfigError(
                f"Telegram rejected publishing to {self.cfg.chat_id} ({exc.message}). "
                "Check PUBLISHER_BOT_TOKEN, PUBLISH_CHAT_ID, and that the bot is a channel admin"
            ) from exc
        except PermanentError as exc:
            await self._quarantine(path, str(exc))
            return
        except Exception as exc:
            await self._transient_failure(path, exc)
            return

        log.info("Published: %s", path.name)
        self._forget(path)
        await self._delete(path)

    async def _send(self, path: Path, size: int) -> None:
        kind = media_kind(path, size)
        try:
            await self._send_as(kind, path)
        except TelegramEntityTooLarge as exc:
            raise PermanentError(f"Telegram: file too large ({exc.message})") from exc
        except TelegramBadRequest as exc:
            if is_chat_problem(exc.message):
                raise ChatConfigError(
                    f"Telegram: {exc.message}. Check PUBLISH_CHAT_ID and the bot's channel rights"
                ) from exc
            if kind == "document":
                raise PermanentError(f"Telegram rejected the file: {exc.message}") from exc
            log.warning("Could not send %s as %s (%s), sending as a document",
                        path.name, kind, exc.message)
            try:
                await self._send_as("document", path)
            except (TelegramBadRequest, TelegramEntityTooLarge) as exc2:
                raise PermanentError(f"Telegram rejected the file: {exc2.message}") from exc2

    async def _send_as(self, kind: str, path: Path) -> None:
        chat_id = self.cfg.chat_id
        caption = render_caption(self.cfg.caption_template, path)
        file = FSInputFile(path, filename=path.name)
        timeout = self.cfg.upload_timeout
        if kind == "video":
            await self.bot.send_video(chat_id, file, caption=caption, supports_streaming=True,
                                      request_timeout=timeout)
        elif kind == "photo":
            await self.bot.send_photo(chat_id, file, caption=caption, request_timeout=timeout)
        elif kind == "animation":
            await self.bot.send_animation(chat_id, file, caption=caption, request_timeout=timeout)
        elif kind == "audio":
            await self.bot.send_audio(chat_id, file, caption=caption, request_timeout=timeout)
        else:
            await self.bot.send_document(chat_id, file, caption=caption, request_timeout=timeout)

    async def _transient_failure(self, path: Path, exc: Exception) -> None:
        attempts = self._attempts.get(path, 0) + 1
        self._attempts[path] = attempts
        reason = f"{type(exc).__name__}: {exc}"
        if attempts >= self.cfg.max_attempts:
            await self._quarantine(path, f"{attempts} failed attempts, last error: {reason}")
            return
        delay = min(MAX_BACKOFF, 15.0 * 2 ** (attempts - 1))
        self._not_before[path] = time.monotonic() + delay
        log.warning("Attempt %d/%d for %s failed (%s). Retry in %.0f s.",
                    attempts, self.cfg.max_attempts, path.name, reason, delay)

    async def _delete(self, path: Path) -> None:
        for _ in range(10):
            try:
                path.unlink(missing_ok=True)
                return
            except PermissionError:
                await asyncio.sleep(1)
        log.error("File %s was published but cannot be deleted (locked by another program). "
                  "It will not be published again; will retry delete later.", path.name)
        self._mark_stuck(path, None)

    async def _quarantine(self, path: Path, reason: str) -> None:
        self._forget(path)
        try:
            dest = self._move_to_failed(path, reason)
        except FileNotFoundError:
            return
        except OSError as exc:
            log.error("Could not move %s to quarantine (%s); skipping it.", path.name, exc)
            self._mark_stuck(path, reason)
            return
        log.error("Quarantined: %s -> %s. Reason: %s", path.name, dest, reason)
        await self._notify_admin(f"⚠️ File not published: {path.name}\nReason: {reason}\n"
                                 f"Moved to {FAILED_DIR_NAME}/")

    def _move_to_failed(self, path: Path, reason: str) -> Path:
        dest = unique_destination(self.failed_dir, path.name)
        path.replace(dest)
        dest.with_name(dest.name + ".error.txt").write_text(
            f"{datetime.now():%Y-%m-%d %H:%M:%S}\n{reason}\n", encoding="utf-8"
        )
        return dest

    async def _notify_admin(self, text: str) -> None:
        if self.cfg.admin_chat_id is None:
            return
        try:
            await self.bot.send_message(self.cfg.admin_chat_id, text[:4000])
        except Exception as exc:
            log.warning("Could not notify the admin: %s", exc)

    def _mark_stuck(self, path: Path, quarantine_reason: str | None) -> None:
        """Remember a file we must not publish again until it can be deleted or moved."""
        try:
            st = path.stat()
        except OSError:
            return
        self._stuck[path] = ((st.st_size, st.st_mtime_ns), quarantine_reason)

    def _retry_stuck(self, path: Path) -> bool:
        """Retry the pending delete/quarantine. True if `path` must be skipped this tick."""
        entry = self._stuck.get(path)
        if entry is None:
            return False
        signature, quarantine_reason = entry
        try:
            st = path.stat()
        except OSError:
            self._stuck.pop(path, None)
            return True
        if (st.st_size, st.st_mtime_ns) != signature:
            self._stuck.pop(path, None)  # a new file with the same name: publish it normally
            return False
        try:
            if quarantine_reason is None:
                path.unlink()
                log.info("Previously published file %s was finally deleted", path.name)
            else:
                self._move_to_failed(path, quarantine_reason)
                log.info("File %s was finally moved to quarantine", path.name)
            self._stuck.pop(path, None)
        except OSError:
            pass
        return True

    def _forget(self, path: Path) -> None:
        self._attempts.pop(path, None)
        self._not_before.pop(path, None)
