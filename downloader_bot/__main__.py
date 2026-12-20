"""Entry point: `python -m downloader_bot`."""

from __future__ import annotations

import asyncio
import logging
import sys

from aiogram import Bot, Dispatcher
from aiogram.utils.token import TokenValidationError

from shared.config import MB, ConfigError, DownloaderConfig
from shared.lock import AlreadyRunning, SingleInstance
from shared.log import setup_logging

from .bot import build_router
from .fetch import Downloader, cleanup_stale

log = logging.getLogger("downloader_bot")

EXIT_CONFIG_ERROR = 2


async def main(cfg: DownloaderConfig) -> None:
    cfg.downloads_dir.mkdir(parents=True, exist_ok=True)
    cleanup_stale(cfg.downloads_dir)

    log.info("made by KRoT55 · github.com/KRoT55")
    log.info(
        "Downloader started. Folder: %s, limit: %s, access: %s",
        cfg.downloads_dir,
        f"{cfg.max_file_bytes // MB} MB" if cfg.max_file_bytes else "none",
        sorted(cfg.allowed_user_ids) or "all users",
    )
    if not cfg.allowed_user_ids:
        log.warning("ALLOWED_USER_IDS is empty — anyone who finds the bot can use it")

    bot = Bot(cfg.token)
    downloader = Downloader(cfg)
    dp = Dispatcher()
    dp.include_router(build_router(cfg, downloader))
    try:
        await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())
    finally:
        await downloader.close()
        await bot.session.close()


def run() -> None:
    try:
        cfg = DownloaderConfig.from_env()
    except ConfigError as exc:
        print(f"Config error: {exc}", file=sys.stderr)
        sys.exit(EXIT_CONFIG_ERROR)
    setup_logging("downloader", cfg.logs_dir, cfg.log_level)
    try:
        with SingleInstance("downloader", cfg.logs_dir):
            asyncio.run(main(cfg))
    except AlreadyRunning as exc:
        print(exc, file=sys.stderr)
        sys.exit(EXIT_CONFIG_ERROR)
    except TokenValidationError:
        log.error("DOWNLOADER_BOT_TOKEN has an invalid format — check .env")
        sys.exit(EXIT_CONFIG_ERROR)
    except KeyboardInterrupt:
        log.info("Stopped by user")


if __name__ == "__main__":
    run()
