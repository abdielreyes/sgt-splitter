"""Server behaviour with the heavy work replaced by fakes."""
import json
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
            return {"name": "Fake GPU", "kind": "cuda", "memory_gb": 16}
        if args[0] == "split":
            chosen = json.loads(args[2])["stems"]
            for s in [*chosen, "other"]:
                (args[1] / f"{s}.flac").write_bytes(b"x")
            return {"stems": [*chosen, "other"], "tuning": 440.0, "duration": 10.0, "split_seconds": 1}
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


def test_choosing_instruments_and_quality(client):
    send = lambda **o: client.post("/api/jobs", files={"file": ("a.mp3", b"x")}, data=o)
    assert send(stems="piano,vocals,nonsense", quality="fast").json()["split"]["stems"] == ["vocals", "piano"]
    assert send().json()["split"]["quality"] == "balanced"
    custom = dict(quality="custom", engine="roformer", overlap=3, passes=2)
    assert send(**custom).json()["split"]["overlap"] == 3
    for bad in ({"stems": ""}, {"stems": "kazoo"}, {"quality": "x"}, {**custom, "overlap": 99}, {**custom, "engine": "x"}):
        assert send(**bad).status_code == (200 if bad == {"stems": ""} else 400), bad
    wait(lambda: all(j.get("analysis") == "done" for j in client.get("/api/jobs").json()))


def test_split_again_replaces_stems_and_keeps_text(client):
    job_id = add_song(client)
    client.put(f"/api/jobs/{job_id}/text", json={"notes": "n", "lyrics": "mine"})
    assert client.post(f"/api/jobs/{job_id}/split", data={"stems": "guitar", "quality": "fast"}).status_code == 200
    get = lambda: client.get(f"/api/jobs/{job_id}").json()
    wait(lambda: get()["status"] == "done" and get()["analysis"] == "done")
    assert get()["stems"] == ["guitar", "other"]
    assert sorted(f.stem for f in (client.data / job_id).glob("*.flac")) == ["guitar", "other"]
    assert client.get(f"/api/jobs/{job_id}/text").json()["lyrics"] == "mine"
    assert client.post(f"/api/jobs/{job_id}/lyrics").status_code == 409  # no vocals any more


def test_failed_second_split_keeps_the_first(client, monkeypatch):
    job_id = add_song(client)

    def boom(*a, **k):
        raise main.worker.TaskError("out of memory")

    monkeypatch.setattr(main.worker, "run_with_retry", boom)
    client.post(f"/api/jobs/{job_id}/split", data={"stems": "guitar"})
    get = lambda: client.get(f"/api/jobs/{job_id}").json()
    wait(lambda: "notice" in get())
    assert get()["status"] == "done" and get()["stems"] == ["vocals", "drums", "bass", "other"]
    assert get()["split"]["stems"] == ["vocals", "drums", "bass"]
    assert (client.data / job_id / "vocals.flac").exists()


def test_songs_from_older_versions(client):
    assert main.options.of_song({"mode": "6"})["stems"] == main.options.INSTRUMENTS
    assert main.options.of_song({"mode": "4"})["engine"] == "demucs"


def test_chords_can_be_detected_again(client):
    job_id = add_song(client)
    url = f"/api/jobs/{job_id}/analysis"
    assert client.post(url, data={"detail": "x"}).status_code == 400
    assert client.post(url, data={"detail": "simple", "tempo": "half"}).status_code == 200
    wait(lambda: client.get(url).json()["state"] == "done")
    assert client.calls.count("analyze") == 2


def test_settings_are_remembered(client, monkeypatch, tmp_path):
    monkeypatch.setattr(main.updates, "FILE", tmp_path / "settings.json")
    assert client.get("/api/settings").json()["auto_update"] is True
    client.put("/api/settings", json={"auto_update": False})
    assert client.get("/api/settings").json()["auto_update"] is False


def test_cleaning_waits_for_songs_in_progress(client, monkeypatch):
    monkeypatch.setattr(main.storage, "clean", lambda items: 5)
    job_id = add_song(client)
    assert client.post("/api/storage/clean", json={"items": ["nope"]}).status_code == 400
    assert client.post("/api/storage/clean", json={"items": ["unused"]}).json() == {"freed": 5}
    main.update(main.jobs[job_id], status="working")
    assert client.post("/api/storage/clean", json={"items": ["unused"]}).status_code == 409
