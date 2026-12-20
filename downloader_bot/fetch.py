"""Download a URL into the downloads folder: direct HTTP first, yt-dlp for pages."""

from __future__ import annotations

import asyncio
import ipaddress
import logging
import mimetypes
import re
import shutil
import socket
import uuid
from dataclasses import dataclass
from email.message import Message
from pathlib import Path, PurePosixPath
from urllib.parse import unquote, urlsplit

import httpx
import yt_dlp

from shared.config import MB, DownloaderConfig
from shared.files import (
    STAGING_DIR_NAME,
    human_size,
    is_temp_name,
    promote,
    reserve_path,
    sanitize_filename,
)

log = logging.getLogger(__name__)

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
)

# Hosts where a plain GET returns an HTML page, so go straight to yt-dlp.
YTDLP_HOSTS = (
    "youtube.com", "youtu.be", "tiktok.com", "instagram.com", "twitter.com", "x.com",
    "vk.com", "vkvideo.ru", "vk.ru", "rutube.ru", "reddit.com", "redd.it", "vimeo.com",
    "dailymotion.com", "twitch.tv", "facebook.com", "fb.watch", "ok.ru", "coub.com",
    "pinterest.com", "soundcloud.com", "bilibili.com", "streamable.com",
)
HTML_TYPES = frozenset({"text/html", "application/xhtml+xml"})

_URL_RE = re.compile(r"https?://[^\s<>\"'«»]+", re.IGNORECASE)
_TRAILING_PUNCT = ".,;:!?)]}'\""
_ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")


class DownloadError(Exception):
    """Expected failure; the message is shown to the user as-is."""


@dataclass(frozen=True)
class DownloadResult:
    path: Path
    size: int
    method: str  # "direct" or "yt-dlp"


def extract_urls(text: str) -> list[str]:
    urls = []
    for match in _URL_RE.finditer(text or ""):
        url = match.group(0).rstrip(_TRAILING_PUNCT)
        if url not in urls:
            urls.append(url)
    return urls


def prefers_ytdlp(url: str) -> bool:
    host = (urlsplit(url).hostname or "").lower()
    return any(host == h or host.endswith("." + h) for h in YTDLP_HOSTS)


def filename_from_response(url: str, content_disposition: str, content_type: str) -> str:
    name = ""
    if content_disposition:
        msg = Message()
        msg["content-disposition"] = content_disposition
        name = msg.get_filename() or ""
    if not name:
        name = unquote(PurePosixPath(urlsplit(url).path).name)
    name = sanitize_filename(name, default="file")
    if "." not in name and content_type:
        ext = mimetypes.guess_extension(content_type) or ""
        name += ext
    return name


def cleanup_stale(downloads_dir: Path) -> None:
    """Remove leftovers of downloads interrupted by a crash or restart."""
    shutil.rmtree(downloads_dir / STAGING_DIR_NAME, ignore_errors=True)
    for part in downloads_dir.glob("*.part"):
        try:
            part.unlink()
            log.info("Removed incomplete file: %s", part.name)
        except OSError as exc:
            log.warning("Could not delete %s: %s", part.name, exc)


class Downloader:
    def __init__(self, cfg: DownloaderConfig) -> None:
        self.cfg = cfg
        self._client = httpx.AsyncClient(
            follow_redirects=True,
            timeout=httpx.Timeout(cfg.http_timeout, connect=20.0),
            headers={"User-Agent": USER_AGENT},
        )

    async def close(self) -> None:
        await self._client.aclose()

    async def download(self, url: str) -> DownloadResult:
        if not self.cfg.allow_private_urls:
            await self._ensure_public(url)
        if not prefers_ytdlp(url):
            result = await self._direct(url)
            if result is not None:
                return result
            log.info("URL is an HTML page, trying yt-dlp: %s", url)
        return await asyncio.to_thread(self._ytdlp, url)

    async def _ensure_public(self, url: str) -> None:
        """Basic SSRF guard: blocks loopback/LAN for the initial host."""
        host = urlsplit(url).hostname
        if not host:
            raise DownloadError("invalid link")
        try:
            infos = await asyncio.get_running_loop().getaddrinfo(
                host, None, type=socket.SOCK_STREAM
            )
        except socket.gaierror:
            return  # let the download itself surface the error
        for info in infos:
            ip = ipaddress.ip_address(info[4][0].split("%", 1)[0])
            if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved:
                raise DownloadError("links to local addresses are not allowed")

    def _too_big(self, size: int) -> DownloadError:
        limit = self.cfg.max_file_bytes
        return DownloadError(
            f"file is over the {limit // MB} MB limit ({human_size(size)}), "
            "the Telegram bot cannot publish it"
        )

    async def _direct(self, url: str) -> DownloadResult | None:
        """Stream a direct file link. Returns None if the URL is an HTML page."""
        limit = self.cfg.max_file_bytes
        try:
            async with self._client.stream("GET", url) as resp:
                if resp.status_code >= 400:
                    raise DownloadError(f"server returned HTTP {resp.status_code}")
                content_type = resp.headers.get("content-type", "").split(";")[0].strip().lower()
                if content_type in HTML_TYPES:
                    return None
                try:
                    expected = int(resp.headers.get("content-length", "0"))
                except ValueError:
                    expected = 0
                if limit and expected > limit:
                    raise self._too_big(expected)

                name = filename_from_response(
                    str(resp.url), resp.headers.get("content-disposition", ""), content_type
                )
                final, part = reserve_path(self.cfg.downloads_dir, name)
                try:
                    written = 0
                    with part.open("wb") as fh:
                        async for chunk in resp.aiter_bytes(256 * 1024):
                            written += len(chunk)
                            if limit and written > limit:
                                raise self._too_big(written)
                            fh.write(chunk)
                    if written == 0:
                        raise DownloadError("server returned an empty file")
                    promote(part, final)
                except BaseException:
                    part.unlink(missing_ok=True)
                    raise
        except httpx.HTTPError as exc:
            raise DownloadError(f"network error: {type(exc).__name__}: {exc}") from exc
        log.info("Downloaded directly: %s (%s) <- %s", final.name, human_size(written), url)
        return DownloadResult(final, written, "direct")

    def _ytdlp_format(self) -> str:
        if self.cfg.ytdlp_format:
            return self.cfg.ytdlp_format
        if not self.cfg.max_file_bytes:
            return "b/bv*+ba"
        mb = self.cfg.max_file_bytes // MB
        # Single-file formats only: merging video+audio would need ffmpeg.
        return f"b[filesize<?{mb}M][filesize_approx<?{mb}M]/b"

    def _ytdlp(self, url: str) -> DownloadResult:
        """Blocking; run in a worker thread."""
        staging = self.cfg.downloads_dir / STAGING_DIR_NAME / uuid.uuid4().hex
        staging.mkdir(parents=True, exist_ok=True)
        opts = {
            "outtmpl": str(staging / "%(title).80B [%(id)s].%(ext)s"),
            "format": self._ytdlp_format(),
            "noplaylist": True,
            "playlistend": 1,
            "windowsfilenames": True,
            "quiet": True,
            "no_warnings": True,
            "noprogress": True,
            "retries": 3,
            "fragment_retries": 3,
            "socket_timeout": 30,
            "logger": _YtdlpLogger(),
            "http_headers": {"User-Agent": USER_AGENT},
        }
        if self.cfg.max_file_bytes:
            opts["max_filesize"] = self.cfg.max_file_bytes
        if self.cfg.ytdlp_cookies:
            opts["cookiefile"] = str(self.cfg.ytdlp_cookies)

        try:
            with yt_dlp.YoutubeDL(opts) as ydl:
                ydl.extract_info(url, download=True)
            files = [p for p in staging.rglob("*") if p.is_file() and not is_temp_name(p.name)]
            if not files:
                limit = self.cfg.max_file_bytes
                hint = f" — likely every format is over {limit // MB} MB" if limit else ""
                raise DownloadError(f"yt-dlp downloaded nothing{hint}")
            staged = max(files, key=lambda p: p.stat().st_size)
            size = staged.stat().st_size
            final, part = reserve_path(self.cfg.downloads_dir, sanitize_filename(staged.name))
            try:
                staged.replace(part)
                promote(part, final)
            except BaseException:
                part.unlink(missing_ok=True)
                raise
        except yt_dlp.utils.DownloadError as exc:
            raise DownloadError(_short_ytdlp_error(exc)) from exc
        finally:
            shutil.rmtree(staging, ignore_errors=True)
        log.info("Downloaded via yt-dlp: %s (%s) <- %s", final.name, human_size(size), url)
        return DownloadResult(final, size, "yt-dlp")


def _short_ytdlp_error(exc: Exception) -> str:
    text = _ANSI_RE.sub("", str(exc)).strip()
    text = re.sub(r"^ERROR:\s*", "", text)
    if "Unsupported URL" in text:
        return "link does not look like a file or a supported video"
    return "yt-dlp: " + (text[:300] + "…" if len(text) > 300 else text)


class _YtdlpLogger:
    def debug(self, msg: str) -> None:
        if not msg.startswith("[debug]"):
            log.debug("yt-dlp: %s", msg)

    def info(self, msg: str) -> None:
        log.debug("yt-dlp: %s", msg)

    def warning(self, msg: str) -> None:
        log.warning("yt-dlp: %s", msg)

    def error(self, msg: str) -> None:
        log.error("yt-dlp: %s", _ANSI_RE.sub("", msg))
