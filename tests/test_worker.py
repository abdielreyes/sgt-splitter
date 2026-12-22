import pytest

from app import worker


def child(monkeypatch, code):
    real = worker.subprocess.Popen
    monkeypatch.setattr(worker.subprocess, "Popen",
                        lambda args, **kw: real([args[0], "-c", code], **kw))


def test_result_and_messages(monkeypatch):
    child(monkeypatch, "from app.worker import send; print('noise'); send(step='x'); send(result=5)")
    seen = []
    assert worker.run(["t"], seen.append) == 5
    assert seen == [{"step": "x"}]


def test_native_crash_is_contained_and_retried(monkeypatch, tmp_path):
    """First run dies with a real access violation, the second one works."""
    flag = (tmp_path / "ran").as_posix()
    child(monkeypatch, f"""
import ctypes, os
from app.worker import send
if not os.path.exists({flag!r}):
    open({flag!r}, 'w').close()
    ctypes.string_at(0)
    os._exit(0)
send(result='ok')""")
    assert worker.run_with_retry(["t"]) == "ok"


def test_gives_up_with_a_message(monkeypatch):
    child(monkeypatch, "import os; os._exit(0)")
    with pytest.raises(worker.TaskError, match="crashed several times"):
        worker.run_with_retry(["t"])


def test_frozen_child_is_killed(monkeypatch):
    child(monkeypatch, "import time; time.sleep(60)")
    with pytest.raises(worker.Crashed):
        worker.run(["t"], stall=1)


def test_errors_are_not_retried(tmp_path):
    (tmp_path / "original.mp3").write_bytes(b"junk")
    with pytest.raises(worker.TaskError, match="Could not read"):
        worker.run_with_retry(["split", tmp_path, "{}", "original.mp3"])
