"""Server behaviour with the heavy work replaced by fakes."""
import time

import pytest
from fastapi.testclient import TestClient

from app import main


@pytest.fixture
def client(monkeypatch, tmp_path):
    calls = []

    def fake(args, on_message=lambda m: None, **kw):
        calls.append(args[0])
        if args[0] == "gpu":
            return "Fake GPU"
        if args[0] == "split":
            return {"stems": ["vocals", "other"], "tuning": 440.0, "duration": 10.0, "split_seconds": 1}
        if args[0] == "analyze":
            return {"bpm": 100.0}
        return {"text": "[00:01.00] detectado", "language": "es"}

    monkeypatch.setattr(main.worker, "run", fake)
    monkeypatch.setattr(main.worker, "run_with_retry", fake)
    monkeypatch.setattr(main, "DATA", tmp_path)
    monkeypatch.setattr(main, "jobs", {})
    monkeypatch.setattr(main, "work", main.queue.Queue())
    with TestClient(main.app, base_url="http://127.0.0.1") as c:
        c.calls, c.data = calls, tmp_path
        yield c


def wait(check):
    for _ in range(100):
        if check():
            return
        time.sleep(0.02)
    raise AssertionError("timed out")


def add_song(client, **values):
    job = client.post("/api/jobs", files={"file": ("a.mp3", b"x")}).json()
    wait(lambda: client.get(f"/api/jobs/{job['id']}").json().get("analysis") == "done")
    if values:
        main.update(main.jobs[job["id"]], **values)
    return job["id"]


def test_retry_failed_download(client, monkeypatch):
    def fail(vid, folder, progress):
        (folder / "original.webm.part").write_bytes(b"half")
        raise main.youtube.LinkError("blocked")

    monkeypatch.setattr(main.youtube, "download", fail)
    job_id = client.post("/api/links", data={"url": "https://youtu.be/jNQXAC9IVRw"}).json()["id"]
    get = lambda: client.get(f"/api/jobs/{job_id}").json()
    wait(lambda: get()["status"] == "error")

    def work(vid, folder, progress):
        assert not list(folder.glob("original.*"))
        return "original.webm", "Title"

    monkeypatch.setattr(main.youtube, "download", work)
    assert "error" not in client.post(f"/api/jobs/{job_id}/retry").json()
    wait(lambda: get()["status"] == "done")
    assert get()["title"] == "Title"


def test_retry_keeps_audio_and_needs_a_failure(client):
    job_id = add_song(client)
    assert client.post(f"/api/jobs/{job_id}/retry").status_code == 409
    main.update(main.jobs[job_id], status="error", error="x")
    client.post(f"/api/jobs/{job_id}/retry")
    wait(lambda: client.get(f"/api/jobs/{job_id}").json()["status"] == "done")
    assert (client.data / job_id / "original.mp3").exists()


def test_text_is_saved(client):
    url = f"/api/jobs/{add_song(client)}/text"
    assert client.get(url).json() == {"notes": "", "lyrics": ""}
    text = {"notes": "capo 2 ñ", "lyrics": "línea 1\nlínea 2"}
    client.put(url, json=text)
    assert client.get(url).json() == text
    assert client.put(url, json={"notes": "x" * 200_001}).status_code == 422


def test_detection_never_touches_my_text(client):
    job_id = add_song(client)
    client.put(f"/api/jobs/{job_id}/text", json={"notes": "n", "lyrics": "mine"})
    url = f"/api/jobs/{job_id}/lyrics"
    assert client.post(url, data={"language": "xx"}).status_code == 400
    client.post(url, data={"language": "es"})
    wait(lambda: client.get(url).json().get("state") == "done")
    assert client.get(url).json()["text"] == "[00:01.00] detectado"
    assert client.get(f"/api/jobs/{job_id}/text").json()["lyrics"] == "mine"
    client.delete(url)
    assert client.get(url).json() == {}


def test_failed_detection_keeps_the_song(client, monkeypatch):
    job_id = add_song(client)

    def boom(*a, **k):
        raise main.worker.TaskError("no singing")

    monkeypatch.setattr(main.worker, "run_with_retry", boom)
    client.post(f"/api/jobs/{job_id}/lyrics")
    wait(lambda: client.get(f"/api/jobs/{job_id}/lyrics").json().get("state") == "error")
    assert client.get(f"/api/jobs/{job_id}").json()["status"] == "done"


def test_cannot_delete_while_busy(client, monkeypatch):
    job_id = add_song(client)
    monkeypatch.setattr(main, "busy", job_id)
    assert client.delete(f"/api/jobs/{job_id}").status_code == 409
    monkeypatch.setattr(main, "busy", None)
    assert client.delete(f"/api/jobs/{job_id}").status_code == 200
    assert client.get(f"/api/jobs/{job_id}").status_code == 404
