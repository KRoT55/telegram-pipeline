import asyncio
from pathlib import Path

from aiogram.exceptions import TelegramBadRequest, TelegramNetworkError
from aiogram.methods import SendDocument

from publisher_bot.publisher import Publisher
from shared.config import MB, PublisherConfig


def make_cfg(tmp_path: Path, **overrides) -> PublisherConfig:
    values = dict(
        token="1:x", downloads_dir=tmp_path, logs_dir=tmp_path / "logs", log_level="INFO",
        max_file_bytes=50 * MB, chat_id="@chan", admin_chat_id=None, poll_interval=1,
        stable_seconds=0, max_attempts=2, upload_timeout=60, caption_template="",
    )
    values.update(overrides)
    return PublisherConfig(**values)


class FakeBot:
    def __init__(self, fail_with=None):
        self.sent = []
        self.fail_with = fail_with

    async def _send(self, kind, chat_id, file, **kwargs):
        if self.fail_with:
            raise self.fail_with
        self.sent.append((kind, Path(file.path).name))

    def __getattr__(self, name):
        if name.startswith("send_"):
            kind = name[len("send_"):]
            return lambda chat_id, file, **kw: self._send(kind, chat_id, file, **kw)
        raise AttributeError(name)


def test_publishes_and_deletes(tmp_path: Path):
    (tmp_path / "a.mp4").write_bytes(b"video")
    (tmp_path / "b.mp4.part").write_bytes(b"partial")
    bot = FakeBot()
    asyncio.run(Publisher(make_cfg(tmp_path), bot).tick())
    assert bot.sent == [("video", "a.mp4")]
    assert not (tmp_path / "a.mp4").exists()
    assert (tmp_path / "b.mp4.part").exists()


def test_oversized_and_empty_files_go_to_quarantine(tmp_path: Path):
    (tmp_path / "big.bin").write_bytes(b"x" * 2048)
    (tmp_path / "empty.txt").write_bytes(b"")
    bot = FakeBot()
    asyncio.run(Publisher(make_cfg(tmp_path, max_file_bytes=1024), bot).tick())
    assert bot.sent == []
    failed = tmp_path / "_failed"
    assert (failed / "big.bin").exists() and (failed / "big.bin.error.txt").exists()
    assert (failed / "empty.txt").exists()


def test_bad_request_on_document_is_permanent(tmp_path: Path):
    (tmp_path / "doc.pdf").write_bytes(b"pdf")
    method = SendDocument(chat_id="@chan", document="x")
    bot = FakeBot(fail_with=TelegramBadRequest(method, "Bad Request: file is broken"))
    asyncio.run(Publisher(make_cfg(tmp_path), bot).tick())
    assert (tmp_path / "_failed" / "doc.pdf").exists()


def test_network_errors_quarantine_after_max_attempts(tmp_path: Path):
    (tmp_path / "doc.pdf").write_bytes(b"pdf")
    method = SendDocument(chat_id="@chan", document="x")
    bot = FakeBot(fail_with=TelegramNetworkError(method, "timeout"))
    publisher = Publisher(make_cfg(tmp_path, max_attempts=2), bot)

    asyncio.run(publisher.tick())
    assert (tmp_path / "doc.pdf").exists()  # first failure: retry later
    publisher._not_before.clear()
    asyncio.run(publisher.tick())
    assert (tmp_path / "_failed" / "doc.pdf").exists()
