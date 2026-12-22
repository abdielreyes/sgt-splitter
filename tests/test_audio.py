import numpy as np
import pytest
import soundfile as sf

from app import audio

SR = audio.SR


def chord(a4, seconds=10):
    t = np.arange(int(SR * seconds)) / SR
    x = sum(np.sin(2 * np.pi * a4 * 2 ** (n / 12) * t) / h for n in (-12, -8, -5, 0) for h in (1,)) * 0.15
    return np.stack([x, x], axis=1).astype(np.float32)


def cents(a, b):
    return 1200 * np.log2(a / b)


@pytest.mark.parametrize("a4", [432, 440, 446, 451])
def test_detects_tuning(a4):
    assert abs(cents(audio.detect_tuning({"other": chord(a4)}), a4)) < 3


def test_silence_has_no_tuning():
    assert audio.detect_tuning({"other": np.zeros((SR * 2, 2), np.float32)}) is None


@pytest.mark.parametrize("fmt", ["wav", "mp3"])
def test_export_brings_446_to_440(tmp_path, fmt):
    src, out = tmp_path / "other.flac", tmp_path / f"out.{fmt}"
    sf.write(src, chord(446), SR, subtype="PCM_24")
    audio.export_mix([(src, 1.0)], cents(440, 446), fmt, out)
    y = audio.decode(out)
    assert abs(cents(audio.detect_tuning({"other": y}), 440)) < 3
    assert len(y) / SR == pytest.approx(10 * 446 / 440, abs=0.1)


def test_zip_keeps_balance_and_length(tmp_path):
    import zipfile
    paths = [tmp_path / "vocals.flac", tmp_path / "bass.flac"]
    for p, g in zip(paths, (1.0, 0.5)):
        sf.write(p, chord(440) * g, SR, subtype="PCM_24")
    work = tmp_path / "w"
    work.mkdir()
    seen = []
    audio.export_zip(paths, 100, "wav", work / "o.zip", work, "Song", seen.append)
    assert seen == sorted(seen) and seen[-1] == 1
    zipfile.ZipFile(work / "o.zip").extractall(tmp_path / "x")
    a, b = (sf.read(tmp_path / "x" / f"Song - {n}.wav")[0] for n in ("vocals", "bass"))
    assert len(a) == len(b)
    assert np.std(a) / np.std(b) == pytest.approx(2, rel=1e-3)


def test_fit_only_lowers_when_clipping():
    quiet, loud = np.full((4, 2), 0.5), np.full((4, 2), 2.0)
    assert audio.fit([quiet])[0] is quiet
    a, b = audio.fit([quiet, loud])
    assert b.max() <= 1 and b.max() / a.max() == pytest.approx(4)


def test_bad_file(tmp_path):
    f = tmp_path / "x.mp3"
    f.write_bytes(b"not audio" * 100)
    with pytest.raises(audio.AudioError):
        audio.decode(f)


@pytest.mark.parametrize("fmt,subtype", [("wav32", "FLOAT"), ("flac", "PCM_24")])
def test_more_export_formats(tmp_path, fmt, subtype):
    x = np.random.default_rng(0).normal(scale=0.1, size=(audio.SR, 2)).astype(np.float32)
    audio.write(tmp_path / "out", x, fmt)
    assert sf.info(tmp_path / "out").subtype == subtype
