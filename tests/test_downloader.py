import pytest

from downloader_bot.fetch import extract_urls, filename_from_response, prefers_ytdlp
from publisher_bot.publisher import is_chat_problem, media_kind, render_caption
from shared.config import MB


def test_extract_urls_strips_punctuation_and_dedupes():
    text = "see https://example.com/a.mp4, and (https://youtu.be/xyz). https://example.com/a.mp4"
    assert extract_urls(text) == ["https://example.com/a.mp4", "https://youtu.be/xyz"]


def test_extract_urls_ignores_non_http():
    assert extract_urls("ftp://x.org/file and plain text") == []


@pytest.mark.parametrize(
    "url, expected",
    [
        ("https://www.youtube.com/watch?v=1", True),
        ("https://youtu.be/1", True),
        ("https://m.vk.com/video1_2", True),
        ("https://notyoutube.com/a.mp4", False),
        ("https://cdn.example.com/file.jpg", False),
    ],
)
def test_prefers_ytdlp(url, expected):
    assert prefers_ytdlp(url) is expected


def test_filename_from_content_disposition_utf8():
    cd = "attachment; filename*=UTF-8''caf%C3%A9.pdf"
    assert filename_from_response("https://x.org/download?id=1", cd, "application/pdf") == "café.pdf"


def test_filename_from_url_path_and_mime():
    assert filename_from_response("https://x.org/media/my%20clip.mp4?x=1", "", "") == "my clip.mp4"
    assert filename_from_response("https://x.org/media/photo", "", "image/png") == "photo.png"
    assert filename_from_response("https://x.org/", "", "image/jpeg") == "file.jpg"


@pytest.mark.parametrize(
    "name, size, kind",
    [
        ("a.mp4", 1, "video"),
        ("a.JPG", 1, "photo"),
        ("a.jpg", 11 * MB, "document"),
        ("a.gif", 1, "animation"),
        ("a.mp3", 1, "audio"),
        ("a.mkv", 1, "document"),
        ("a.pdf", 1, "document"),
    ],
)
def test_media_kind(tmp_path, name, size, kind):
    assert media_kind(tmp_path / name, size) == kind


def test_render_caption(tmp_path):
    path = tmp_path / "clip.mp4"
    assert render_caption("", path) is None
    assert render_caption("New: {stem}", path) == "New: clip"
    assert render_caption("broken {oops}", path) == "broken {oops}"


def test_is_chat_problem():
    assert is_chat_problem("Bad Request: chat not found")
    assert is_chat_problem("Bad Request: not enough rights to send photos to the chat")
    assert not is_chat_problem("Bad Request: IMAGE_PROCESS_FAILED")
