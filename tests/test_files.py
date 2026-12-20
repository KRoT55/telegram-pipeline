from pathlib import Path

import pytest

from shared.files import (
    is_ready_candidate,
    promote,
    reserve_path,
    sanitize_filename,
    unique_destination,
)


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("video.mp4", "video.mp4"),
        ('a<b>c:"d|e?f*.jpg', "a_b_c__d_e_f_.jpg"),
        ("CON.txt", "_CON.txt"),
        ("name. . ", "name"),
        ("", "file"),
        ("...", "file"),
        ("~$draft.docx", "$draft.docx"),
        ("Hello world.mp4", "Hello world.mp4"),
    ],
)
def test_sanitize_filename(raw, expected):
    assert sanitize_filename(raw) == expected


def test_sanitize_filename_keeps_extension_when_truncating():
    name = sanitize_filename("x" * 300 + ".mp4", max_length=50)
    assert len(name) == 50
    assert name.endswith(".mp4")


def test_reserve_path_claims_unique_names(tmp_path: Path):
    final1, part1 = reserve_path(tmp_path, "clip.mp4")
    final2, part2 = reserve_path(tmp_path, "clip.mp4")
    assert final1.name == "clip.mp4" and part1.name == "clip.mp4.part"
    assert final2.name == "clip (1).mp4"
    assert part1.exists() and part2.exists()

    part1.write_bytes(b"data")
    promote(part1, final1)
    assert final1.read_bytes() == b"data" and not part1.exists()

    part2.unlink()
    final3, _ = reserve_path(tmp_path, "clip.mp4")
    assert final3.name == "clip (1).mp4"


def test_unique_destination(tmp_path: Path):
    (tmp_path / "a.txt").write_text("x")
    assert unique_destination(tmp_path, "a.txt").name == "a (1).txt"
    assert unique_destination(tmp_path, "b.txt").name == "b.txt"


@pytest.mark.parametrize(
    "name, ready",
    [
        ("video.mp4", True),
        ("video.mp4.part", False),
        ("video.mp4.PART", False),
        ("x.ytdl", False),
        ("x.crdownload", False),
        (".hidden.mp4", False),
        ("~lock.docx", False),
        ("desktop.ini", False),
        ("Thumbs.db", False),
    ],
)
def test_is_ready_candidate(tmp_path: Path, name, ready):
    path = tmp_path / name
    path.write_bytes(b"1")
    assert is_ready_candidate(path) is ready


def test_directories_are_not_candidates(tmp_path: Path):
    (tmp_path / "_failed").mkdir()
    assert not is_ready_candidate(tmp_path / "_failed")
