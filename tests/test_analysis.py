import numpy as np
import pytest

from app import analysis
from app.audio import SR


def song(progression, bpm, a4=440.0, beats_per_chord=4):
    """Drums, bass and a decaying-harmonics keyboard playing (root, quality) chords."""
    step = 60 / bpm
    n = int(SR * step * beats_per_chord * len(progression))
    drums, bass, other = np.zeros(n), np.zeros(n), np.zeros(n)
    rng = np.random.default_rng(0)

    def tone(midi, length):
        t = np.arange(int(SR * length)) / SR
        f = a4 * 2 ** ((midi - 69) / 12)
        return sum(np.sin(2 * np.pi * f * h * t) / h**1.5 for h in range(1, 6)) * np.exp(-1.5 * t)

    def put(track, x, at):
        i = int(at * SR)
        x = x[: n - i]
        track[i: i + len(x)] += x

    for c, (root, q) in enumerate(progression):
        for b in range(beats_per_chord):
            at = (c * beats_per_chord + b) * step
            put(drums, rng.normal(size=2000) * np.exp(-np.arange(2000) / 300) * 0.4, at)
            put(bass, 0.3 * tone(36 + root, step), at)
            for note in analysis.QUALITIES[q][0]:
                put(other, 0.12 * tone(60 + root + note, step), at)
    return {k: np.stack([v, v], 1).astype(np.float32) for k, v in (("drums", drums), ("bass", bass), ("other", other))}


def accuracy(result, progression, bpm):
    """Share of beats (sampled mid-beat) with exactly the right chord."""
    total = 4 * len(progression)
    hits = 0
    for b in range(total):
        t = (b + 0.5) * 60 / bpm
        c = next(c for c in result["chords"] if c["start"] <= t < c["end"])
        hits += (c["root"], c["quality"]) == progression[b // 4]
    return hits / total


@pytest.mark.parametrize("bpm,a4", [(74, 440), (120, 446), (138, 432)])
def test_bpm_and_triads(bpm, a4):
    prog = [(7, ""), (2, ""), (4, "m"), (0, "")] * 4  # G D Em C
    r = analysis.analyze(song(prog, bpm, a4), a4)
    assert r["bpm"] == pytest.approx(bpm, rel=0.01)
    assert accuracy(r, prog, bpm) >= 0.95


def test_seventh_chords():
    prog = [(2, "m7"), (7, "7"), (0, "maj7"), (9, "m7")] * 3
    assert accuracy(analysis.analyze(song(prog, 100), 440), prog, 100) >= 0.8


def test_follows_tempo_changes():
    a, b = song([(0, "")] * 10, 100), song([(0, "")] * 10, 110)
    r = analysis.analyze({k: np.concatenate((a[k], b[k])) for k in a}, 440)
    assert r["tempo"][10] == pytest.approx(100, rel=0.02)
    assert r["tempo"][-10] == pytest.approx(110, rel=0.02)


def test_silence():
    r = analysis.analyze({"drums": np.zeros((SR * 3, 2), np.float32), "other": np.zeros((SR * 3, 2), np.float32)}, None)
    assert r["bpm"] is None and r["beats"] == [] and all(c["root"] is None for c in r["chords"])


def test_flat_spelling():
    prog = [(5, ""), (10, ""), (0, ""), (5, "")] * 3  # F Bb C F
    r = analysis.analyze(song(prog, 90), 440)
    assert r["flats"] and "Bb" in [analysis.name(c, r["flats"]) for c in r["chords"]]


def test_full_length_song():
    """librosa's own beat tracker crashed Python at this length."""
    prog = [(7, ""), (2, ""), (4, "m"), (0, "")] * 30  # 5:20
    r = analysis.analyze(song(prog, 90), 440)
    assert r["bpm"] == pytest.approx(90, rel=0.01)
    assert accuracy(r, prog, 90) >= 0.95


def test_options():
    prog = [(2, "m7"), (7, "7"), (0, "maj7"), (9, "m7")] * 3
    r = analysis.analyze(song(prog, 100), 440, detail="simple")
    assert {c["quality"] for c in r["chords"]} <= {"", "m"}
    half = analysis.analyze(song(prog, 120), 440, tempo="half")
    assert half["bpm"] == pytest.approx(60, rel=0.02)
