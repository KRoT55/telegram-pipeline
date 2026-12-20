"""Entry point: `python -m publisher_bot`."""

from __future__ import annotations

import asyncio
import logging
import sys

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError, TelegramUnauthorizedError
from aiogram.utils.token import TokenValidationError

from shared.config import ConfigError, PublisherConfig
from shared.lock import AlreadyRunning, SingleInstance
from shared.log import setup_logging

from .publisher import Publisher

log = logging.getLogger("publisher_bot")

EXIT_CONFIG_ERROR = 2


async def check_setup(bot: Bot, cfg: PublisherConfig) -> None:
    """Log obvious misconfiguration early; network problems are not fatal here."""
    me = await bot.get_me()
    log.info("Publisher bot: @%s", me.username)
    try:
        chat = await bot.get_chat(cfg.chat_id)
        log.info("Publish channel: %s (%s)", chat.title or chat.username, chat.id)
    except TelegramAPIError as exc:
        log.error("No access to PUBLISH_CHAT_ID=%s: %s. Add the bot as a channel admin.",
                  cfg.chat_id, exc.message)


async def main(cfg: PublisherConfig) -> None:
    cfg.downloads_dir.mkdir(parents=True, exist_ok=True)
    log.info("made by KRoT55 · github.com/KRoT55")
    bot = Bot(cfg.token)
    try:
        try:
            await check_setup(bot, cfg)
        except TelegramUnauthorizedError:
            raise
        except Exception as exc:
            log.warning("Startup check failed (%s), continuing", exc)
        await Publisher(cfg, bot).run_forever()
    finally:
        await bot.session.close()


def run() -> None:
    try:
        cfg = PublisherConfig.from_env()
    except ConfigError as exc:
        print(f"Config error: {exc}", file=sys.stderr)
        sys.exit(EXIT_CONFIG_ERROR)
    setup_logging("publisher", cfg.logs_dir, cfg.log_level)
    try:
        with SingleInstance("publisher", cfg.logs_dir):
            asyncio.run(main(cfg))
    except AlreadyRunning as exc:
        print(exc, file=sys.stderr)
        sys.exit(EXIT_CONFIG_ERROR)
    except (TokenValidationError, TelegramUnauthorizedError):
        log.error("PUBLISHER_BOT_TOKEN is invalid — check .env")
        sys.exit(EXIT_CONFIG_ERROR)
    except KeyboardInterrupt:
        log.info("Stopped by user")


if __name__ == "__main__":
    run()
