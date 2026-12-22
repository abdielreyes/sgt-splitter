import os
import time

import pytest

from app import storage, updates


@pytest.fixture
def home(monkeypatch, tmp_path):
    for name in ("data/song", "models", "temp"):
        (tmp_path / name).mkdir(parents=True)
    monkeypatch.setattr(storage, "HOME", tmp_path)
    monkeypatch.setattr(storage, "DATA", tmp_path / "data")
    monkeypatch.setattr(storage, "MODELS", tmp_path / "models")
    monkeypatch.setattr(storage.tempfile, "gettempdir", lambda: str(tmp_path / "temp"))
    return tmp_path


def put(path, age=0):
    path.parent.mkdir(exist_ok=True, parents=True)
    path.write_bytes(b"x" * 100)
    os.utime(path, (time.time() - age,) * 2)
    return path


def test_only_what_is_not_needed_is_offered_as_safe(home):
    old, current = put(home / "models/f7e0c4bc-ba3fe64a.th"), put(home / "models/BS-Roformer-SW.ckpt")
    index = put(home / "models/download_checks.json")
    songs = [put(home / "data/song" / n, 9999) for n in ("job.json", "original.mp3", "vocals.flac", "text.json", "lyrics_ai.txt")]
    half, fresh = put(home / "data/song/vocals.new", 9999), put(home / "data/song/drums.new")
    items = {i["id"]: i for i in storage.report()["items"]}
    assert {k for k, v in items.items() if v["safe"]} == {"unused", "leftovers"}
    assert storage.clean([k for k, v in items.items() if v["safe"]]) == 200
    assert not old.exists() and not half.exists()
    assert all(f.exists() for f in [current, index, fresh, *songs])
    assert storage.clean(["roformer"]) == 100 and not current.exists()


def test_every_model_in_use_is_known():
    from app import options, separation

    known = {f for _, _, files in storage.KNOWN.values() for f in files}
    assert set(separation.MODELS.values()) <= known
    whisper = {"turbo": "large-v3-turbo.pt", "large-v2": "large-v2.pt"}
    assert {whisper[p["model"]] for p in options.LYRICS.values()} <= known


@pytest.mark.parametrize("mine,latest,newer", [("v1.1.0", "v1.2.0", True), ("v1.10.0", "v1.9.0", False),
                                               ("v1.2.0", "v1.2.0", False), ("", "v9.0.0", False)])
def test_update_check(monkeypatch, mine, latest, newer):
    import io

    monkeypatch.setattr(updates, "VERSION", mine)
    monkeypatch.setattr(updates.urllib.request, "urlopen", lambda *a, **k: io.BytesIO(b'{"tag_name": "%s"}' % latest.encode()))
    assert updates.check()["newer"] is newer
