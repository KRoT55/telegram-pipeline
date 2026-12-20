"""Tests for arena grafts (SingleInstance + SSRF)."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from downloader_bot.fetch import DownloadError, Downloader
from shared.config import MB, DownloaderConfig
from shared.lock import AlreadyRunning, SingleInstance


def make_downloader_cfg(tmp_path: Path, **overrides) -> DownloaderConfig:
    values = dict(
        token="1:x",
        downloads_dir=tmp_path,
        logs_dir=tmp_path / "logs",
        log_level="INFO",
        max_file_bytes=50 * MB,
        allowed_user_ids=frozenset(),
        max_parallel=1,
        http_timeout=5.0,
        ytdlp_format="",
        ytdlp_cookies=None,
        allow_private_urls=False,
    )
    values.update(overrides)
    return DownloaderConfig(**values)


def test_single_instance_blocks_second(tmp_path: Path):
    with SingleInstance("publisher", tmp_path):
        with pytest.raises(AlreadyRunning):
            with SingleInstance("publisher", tmp_path):
                pass


def test_private_url_blocked_by_default(tmp_path: Path):
    dl = Downloader(make_downloader_cfg(tmp_path))

    async def run() -> None:
        try:
            with pytest.raises(DownloadError, match="local"):
                await dl.download("http://127.0.0.1/file.mp4")
        finally:
            await dl.close()

    asyncio.run(run())
