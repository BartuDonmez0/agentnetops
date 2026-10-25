"""İstatistik, olay kaydı ve lab kilidi."""

import json
import threading
import time

import pytest

from agentnetops import events, stats
from agentnetops.lablock import LabBusy, holder, lab_lock


def test_wilson_known_values():
    lo, hi = stats.wilson(16, 16)
    assert lo == pytest.approx(0.806, abs=0.002) and hi == 1.0
    lo, hi = stats.wilson(5, 16)
    assert 0.12 < lo < 0.15 and 0.55 < hi < 0.58
    assert stats.wilson(0, 0) == (0.0, 1.0)


def test_wilson_rejects_bad_input():
    with pytest.raises(ValueError):
        stats.wilson(5, 3)


def test_fmt_rate():
    assert stats.fmt_rate(16, 16) == "16/16 (%100, GA %81–100)"
    assert stats.fmt_rate(0, 0) == "–"


def test_events_roundtrip(tmp_path):
    ev = events.Events(tmp_path, source="sim", ref="S1")
    ev.emit("start", "x")
    ev.emit("injected", "y", seconds=1.5)
    rows = events.tail(tmp_path)
    assert [r["stage"] for r in rows] == ["start", "injected"]
    assert rows[1]["seconds"] == 1.5 and rows[0]["kind"] == "event"


def test_events_unknown_stage(tmp_path):
    with pytest.raises(ValueError):
        events.Events(tmp_path, source="x").emit("bilinmeyen")


def test_events_tail_skips_corrupt_lines(tmp_path):
    (tmp_path / "runs").mkdir()
    (tmp_path / "runs" / "events.jsonl").write_text('{"stage":"start"}\nbozuk satır\n' + json.dumps({"stage": "done"}))
    assert [r["stage"] for r in events.tail(tmp_path)] == ["start", "done"]


def test_lab_lock_excludes_second_holder(tmp_path):
    entered = threading.Event()
    release = threading.Event()

    def first():
        with lab_lock(tmp_path, "birinci"):
            entered.set()
            release.wait(5)

    t = threading.Thread(target=first)
    t.start()
    entered.wait(5)
    assert "birinci" in holder(tmp_path)
    start = time.monotonic()
    with pytest.raises(LabBusy):
        with lab_lock(tmp_path, "ikinci", timeout_s=1):
            pass
    assert time.monotonic() - start >= 1
    release.set()
    t.join()
    with lab_lock(tmp_path, "üçüncü", timeout_s=1):
        assert "üçüncü" in holder(tmp_path)
