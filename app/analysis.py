"""Beat, tempo and chord tracking, using the separated stems.

Drums give the beat, bass suggests the chord root, and everything except
drums and vocals gives the harmony.
"""
import librosa
import numpy as np

from . import audio

SR = 22050
HOP = 512
SHARPS = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]
FLATS = ["C", "Db", "D", "Eb", "E", "F", "Gb", "G", "Ab", "A", "Bb", "B"]
# suffix: (notes above the root, handicap so that richer chords need real evidence)
QUALITIES = {
    "": ((0, 4, 7), 0.0),
    "m": ((0, 3, 7), 0.0),
    "7": ((0, 4, 7, 10), 0.03),
    "maj7": ((0, 4, 7, 11), 0.03),
    "m7": ((0, 3, 7, 10), 0.03),
    "sus4": ((0, 5, 7), 0.04),
    "dim": ((0, 3, 6), 0.05),
}
STATES = [(root, q) for q in QUALITIES for root in range(12)]
BASS_WEIGHT = 0.25
KEY_WEIGHT = 0.06
SWITCH_COST = {"few": 0.22, "normal": 0.12, "many": 0.06}


def mono(x):
    return librosa.resample(x.mean(axis=1), orig_sr=audio.SR, target_sr=SR, res_type="soxr_hq")


def track_beats(stems, tempo="auto"):
    """Beat times in seconds. Empty if there is no clear pulse."""
    envelope = librosa.onset.onset_strength(y=mono(sum(stems.values())), sr=SR, hop_length=HOP)
    if envelope.max() <= 0:
        return np.array([])
    if "drums" in stems:  # raw strengths, so sections without drums fall back to the full mix
        envelope = envelope + librosa.onset.onset_strength(y=mono(stems["drums"]), sr=SR, hop_length=HOP)
    bpm = float(np.squeeze(librosa.feature.tempo(onset_envelope=envelope, sr=SR, hop_length=HOP)))
    bpm *= {"half": 0.5, "auto": 1, "double": 2}[tempo]
    beats = beat_path(envelope, 60 * SR / HOP / bpm)
    return librosa.frames_to_time(beats, sr=SR, hop_length=HOP) if len(beats) >= 8 else np.array([])


def beat_path(envelope, period, tightness=100):
    """Dynamic programming beat tracker (Ellis, 2007): strong onsets, evenly spaced.

    Done here because librosa.beat.beat_track (1.0.1 with numba 0.68.1) crashes
    the whole process on full-length songs on Windows.
    """
    reach = np.arange(-round(2 * period), -round(period / 2) + 1)  # candidate distances to the previous beat
    penalty = tightness * np.log(-reach / period) ** 2
    width = np.arange(-round(period), round(period) + 1)
    local = np.convolve(envelope / envelope.std(), np.exp(-0.5 * (width * 32 / period) ** 2), "same")
    pad = len(reach) + round(period / 2)
    score = np.zeros(len(local) + pad)  # leading zeros: the first beat has no predecessor
    previous = np.full(len(local), -1)
    for i, strength in enumerate(local):
        candidates = score[i + pad + reach] - penalty
        best = int(candidates.argmax())
        score[i + pad] = strength + candidates[best]
        previous[i] = i + reach[best]
    beats = [int(score[-round(period):].argmax()) + len(local) - round(period)]
    while previous[beats[-1]] >= 0:
        beats.append(int(previous[beats[-1]]))
    return np.array(beats[::-1])


def local_tempo(beats, window=16):
    """BPM around each beat, from a straight-line fit over neighbouring beats."""
    out = []
    for i in range(len(beats)):
        lo = max(0, min(i - window // 2, len(beats) - window - 1))
        t = beats[lo: lo + window + 1]
        out.append(60 / np.polyfit(np.arange(len(t)), t, 1)[0])
    return np.array(out)


def chroma(y, tuning, fmin, octaves):
    c = librosa.feature.chroma_cqt(y=y, sr=SR, hop_length=HOP, tuning=tuning, norm=None,
                                   fmin=librosa.note_to_hz(fmin), n_octaves=octaves, bins_per_octave=36)
    return c


def per_segment(c, edges):
    frames = np.clip(librosa.time_to_frames(edges, sr=SR, hop_length=HOP), 0, c.shape[1])
    return np.stack([c[:, a: max(b, a + 1)].mean(axis=1) if a < c.shape[1] else np.zeros(12)
                     for a, b in zip(frames[:-1], frames[1:])])


def scale_of(harmony):
    """The 7 pitch classes of the best fitting major scale, and its tonic."""
    major = np.array([0, 2, 4, 5, 7, 9, 11])
    profile = harmony.sum(axis=0)
    tonic = max(range(12), key=lambda k: profile[(major + k) % 12].sum())
    return set((major + tonic) % 12), tonic


def track_chords(stems, tuning_hz, beats, duration, detail="full", changes="normal"):
    """List of (start, end, root 0-11 or None, quality)."""
    pitched = [k for k in stems if k not in ("drums", "vocals")]
    chordal = [k for k in pitched if k != "bass"] or pitched
    if not chordal:
        return [], 0
    tuning = 12 * np.log2((tuning_hz or 440) / 440)  # fraction of a semitone
    edges = np.concatenate(([0.0], beats, [duration])) if len(beats) else np.append(np.arange(0, duration, 0.5), duration)
    edges = np.concatenate((edges[:1], edges[1:][np.diff(edges) > 0.02]))

    # Bins are thirds of a semitone here; librosa expects tuning in bins.
    harmony = per_segment(chroma(mono(sum(stems[k] for k in chordal)), tuning * 3, "C2", 5), edges)
    bass = per_segment(chroma(mono(stems["bass"]), tuning * 3, "C1", 3), edges) if "bass" in stems else np.zeros_like(harmony)
    scale, tonic = scale_of(harmony)

    level = np.linalg.norm(harmony, axis=1)
    silent = level < 0.03 * np.percentile(level, 95) + 1e-9
    compact = np.sqrt(harmony)
    compact /= np.linalg.norm(compact, axis=1, keepdims=True) + 1e-9
    bass = bass / (bass.sum(axis=1, keepdims=True) + 1e-9)

    cost = SWITCH_COST[changes]
    scores = np.zeros((len(harmony), len(STATES)))
    for s, (root, q) in enumerate(STATES):
        notes, handicap = QUALITIES[q]
        pcs = [(root + n) % 12 for n in notes]
        diatonic = KEY_WEIGHT if set(pcs) <= scale else 0
        scores[:, s] = compact[:, pcs].sum(axis=1) / np.sqrt(len(pcs)) + BASS_WEIGHT * bass[:, root] + diatonic - handicap
        if detail == "simple" and q not in ("", "m"):
            scores[:, s] = -np.inf

    # Viterbi: staying on a chord is free, changing has a cost.
    best, back = scores[0].copy(), []
    for row in scores[1:]:
        top = int(best.argmax())
        change = best[top] - cost > best
        back.append(np.where(change, top, np.arange(len(STATES))))
        best = np.where(change, best[top] - cost, best) + row
    path = [int(best.argmax())]
    for pointers in reversed(back):
        path.append(int(pointers[path[-1]]))
    path.reverse()

    merged = []
    for start, end, state, quiet in zip(edges[:-1], edges[1:], path, silent):
        root, q = (None, "") if quiet else STATES[state]
        if merged and merged[-1][2:] == [root, q]:
            merged[-1][1] = end
        else:
            merged.append([start, end, root, q])
    return merged, tonic


def analyze(stems, tuning_hz, on_progress=lambda p: None, detail="full", changes="normal", tempo="auto"):
    duration = len(next(iter(stems.values()))) / audio.SR
    on_progress(0.2)  # reading the stems is the first part
    beats = track_beats(stems, tempo)
    on_progress(0.5)
    chords, tonic = track_chords(stems, tuning_hz, beats, duration, detail, changes)
    speeds = local_tempo(beats) if len(beats) else np.array([])
    return {
        "bpm": round(float(np.median(speeds)), 1) if len(speeds) else None,
        "beats": [round(float(b), 3) for b in beats],
        "tempo": [round(float(t), 1) for t in speeds],
        "flats": tonic in (5, 10, 3, 8, 1),
        "chords": [{"start": round(float(a), 3), "end": round(float(b), 3), "root": r, "quality": q}
                   for a, b, r, q in chords],
    }


def name(chord, flats=False):
    return "N" if chord["root"] is None else (FLATS if flats else SHARPS)[chord["root"]] + chord["quality"]
