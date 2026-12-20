import os
from pathlib import Path

from publisher_bot.watcher import StabilityTracker, list_candidates


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


def test_file_is_ready_only_after_it_stops_changing(tmp_path: Path):
    clock = FakeClock()
    tracker = StabilityTracker(stable_seconds=5, clock=clock)
    f = tmp_path / "a.mp4"
    f.write_bytes(b"1")

    assert tracker.ready([f]) == []
    clock.now = 3
    f.write_bytes(b"12")  # still growing: timer restarts
    assert tracker.ready([f]) == []
    clock.now = 7
    assert tracker.ready([f]) == []
    clock.now = 8.5
    assert tracker.ready([f]) == [f]


def test_ready_files_are_sorted_oldest_first(tmp_path: Path):
    clock = FakeClock()
    tracker = StabilityTracker(stable_seconds=0, clock=clock)
    new, old = tmp_path / "new.jpg", tmp_path / "old.jpg"
    new.write_bytes(b"n")
    old.write_bytes(b"o")
    os.utime(old, (1_000_000, 1_000_000))
    assert tracker.ready([new, old]) == [old, new]


def test_vanished_files_are_dropped(tmp_path: Path):
    tracker = StabilityTracker(stable_seconds=0, clock=FakeClock())
    f = tmp_path / "gone.mp4"
    assert tracker.ready([f]) == []


def test_list_candidates_skips_parts_and_subdirs(tmp_path: Path):
    (tmp_path / "ok.mp4").write_bytes(b"1")
    (tmp_path / "wip.mp4.part").write_bytes(b"1")
    (tmp_path / ".staging").mkdir()
    (tmp_path / "_failed").mkdir()
    (tmp_path / "_failed" / "bad.mp4").write_bytes(b"1")
    assert [p.name for p in list_candidates(tmp_path)] == ["ok.mp4"]
    assert list_candidates(tmp_path / "missing") == []
