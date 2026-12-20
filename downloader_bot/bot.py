"""Telegram handlers of the downloader bot."""

from __future__ import annotations

import asyncio
import logging

from aiogram import F, Router
from aiogram.filters import Command, CommandStart
from aiogram.types import Message

from shared.config import DownloaderConfig
from shared.files import human_size

from .fetch import Downloader, DownloadError, extract_urls

log = logging.getLogger(__name__)

MAX_URLS_PER_MESSAGE = 10

HELP_TEXT = (
    "Send a link (http/https) and I will download the file into the publish folder.\n\n"
    "Supported: direct links to videos/images/documents, and video-host pages "
    "(YouTube, TikTok, VK, Rutube, and others via yt-dlp).\n\n"
    "/id — show your Telegram ID\n\n"
    "made by KRoT55 · github.com/KRoT55"
)


def _short(url: str, limit: int = 60) -> str:
    return url if len(url) <= limit else url[: limit - 1] + "…"


def urls_from_message(message: Message) -> list[str]:
    text = message.text or message.caption or ""
    entities = message.entities or message.caption_entities or []
    urls: list[str] = []
    for entity in entities:
        if entity.type == "text_link" and entity.url:
            urls.append(entity.url)
        elif entity.type == "url":
            urls.append(entity.extract_from(text))
    urls.extend(extract_urls(text))
    unique = []
    for url in urls:
        if url.lower().startswith(("http://", "https://")) and url not in unique:
            unique.append(url)
    return unique


def build_router(cfg: DownloaderConfig, downloader: Downloader) -> Router:
    router = Router(name="downloader")
    semaphore = asyncio.Semaphore(cfg.max_parallel)

    def allowed(message: Message) -> bool:
        if not cfg.allowed_user_ids:
            return True
        return message.from_user is not None and message.from_user.id in cfg.allowed_user_ids

    @router.message(Command("id"))
    async def show_id(message: Message) -> None:
        user_id = message.from_user.id if message.from_user else "unknown"
        await message.answer(f"Your Telegram ID: {user_id}")

    @router.message(lambda m: not allowed(m))
    async def deny(message: Message) -> None:
        user = message.from_user
        log.warning("Access denied: %s (@%s)", user and user.id, user and user.username)
        await message.answer("⛔ You do not have access to this bot. Find your ID with /id")

    @router.message(CommandStart())
    @router.message(Command("help"))
    async def start(message: Message) -> None:
        await message.answer(HELP_TEXT)

    @router.message(F.text | F.caption)
    async def on_text(message: Message) -> None:
        urls = urls_from_message(message)
        if not urls:
            await message.answer("No link found. Send an address that starts with http:// or https://")
            return
        if len(urls) > MAX_URLS_PER_MESSAGE:
            await message.answer(f"Taking the first {MAX_URLS_PER_MESSAGE} links out of {len(urls)}.")
        for url in urls[:MAX_URLS_PER_MESSAGE]:
            await _handle_url(message, url)

    async def _handle_url(message: Message, url: str) -> None:
        queued = semaphore.locked()
        status = await message.reply(
            f"🕒 Queued: {_short(url)}" if queued else f"⏳ Downloading: {_short(url)}"
        )
        async with semaphore:
            if queued:
                await _edit(status, f"⏳ Downloading: {_short(url)}")
            try:
                result = await downloader.download(url)
            except DownloadError as exc:
                log.info("Could not download %s: %s", url, exc)
                await _edit(status, f"❌ Could not download: {exc}")
                return
            except Exception:
                log.exception("Unexpected error while downloading %s", url)
                await _edit(status, "❌ Internal error, see the downloader log for details.")
                return
        await _edit(status, f"✅ File downloaded: {result.path.name} ({human_size(result.size)})")

    @router.message()
    async def other(message: Message) -> None:
        await message.answer("Send a link as text. /help for hints.")

    return router


async def _edit(status: Message, text: str) -> None:
    try:
        await status.edit_text(text)
    except Exception as exc:  # message deleted, flood control, etc.
        log.debug("Could not update status: %s", exc)
        try:
            await status.answer(text)
        except Exception:
            log.warning("Could not send status to the user: %s", text)
