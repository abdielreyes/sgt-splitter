"""Lyrics: AI transcription of the vocals stem, and online search."""
import json
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from types import SimpleNamespace

import numpy as np

from . import device, progress
from .paths import MODELS as MODELS_DIR

RATE = 16000
LANGUAGES = {"auto", "es", "en", "pt", "fr", "it", "de", "ca", "nl", "pl", "ru", "ja", "ko", "zh"}
# Credits Whisper learned from subtitle files and tends to invent over silence.
CREDITS = re.compile(r"amara\.org|subt[ií]tulos (por|realizados)|subtitles by|thanks for watching|gracias por ver", re.I)


class LyricsError(Exception):
    pass


# ---------- AI ----------

def loudness(x, seconds=0.1):
    """RMS of consecutive short blocks."""
    n = int(RATE * seconds)
    blocks = x[: len(x) // n * n].reshape(-1, n)
    return np.sqrt((blocks**2).mean(axis=1))


def busiest_window(x, seconds=30):
    """The stretch with most singing. Songs often start with an instrumental intro."""
    level = loudness(x)
    width = min(len(level), seconds * 10)
    total = np.convolve(level, np.ones(width), "valid")
    start = int(total.argmax()) * RATE // 10
    return x[start: start + seconds * RATE]


def sung_stretches(level, gap=3.0, pad=0.4):
    """Start, end, start, end... in seconds, joining pauses shorter than gap."""
    loud = np.flatnonzero(level > 0.08 * np.percentile(level, 95)) / 10
    if not len(loud):
        return []
    breaks = np.flatnonzero(np.diff(loud) > gap)
    starts, ends = loud[np.r_[0, breaks + 1]], loud[np.r_[breaks, len(loud) - 1]] + 0.1
    out = []
    for a, b in zip(starts, ends):
        if b - a >= 0.5:
            out += [round(max(0.0, float(a) - pad), 2), round(min(len(level) / 10, float(b) + pad), 2)]
    return out


def to_lines(segments, level):
    """Group words into (start, end, text) lines, dropping text over silence."""
    lines = []
    floor = 0.05 * np.percentile(level, 95)
    for seg in segments:
        if CREDITS.search(seg["text"]):
            continue
        words = seg.get("words") or [{"word": seg["text"], "start": seg["start"], "end": seg["end"]}]
        current = []
        for w in words:
            text = "".join(c["word"] for c in current)
            if current and (w["start"] - current[-1]["end"] > (0.5 if len(current) > 2 else 1.0) or len(text) > 45):
                lines.append(current)
                current = []
            current.append(w)
        lines.append(current)
    out = []
    for words in lines:
        text = "".join(w["word"] for w in words).strip(" \t♪♫🎵🎶")  # Whisper marks singing with notes
        a, b = float(words[0]["start"]), float(words[-1]["end"])
        sung = level[int(a * 10): int(b * 10) + 1]
        if text and text.lower() not in ("music", "música") and len(sung) and sung.max() > floor:
            out.append((a, b, text))
    return out


def to_lrc(lines, gap=6):
    """LRC text, with an empty line where the singing pauses."""
    out, last = [], None
    for start, end, text in lines:
        if last is not None and start - last > gap:
            out.append("")
        cs = round(start * 100)
        out.append(f"[{cs // 6000:02d}:{cs // 100 % 60:02d}.{cs % 100:02d}] {text}")
        last = end
    return "\n".join(out)


def load_model(name, kind, on_step=lambda s: None, on_progress=lambda p: None):
    import whisper

    whisper.tqdm = progress.reporter(on_progress, lambda: on_step("Downloading lyrics model"), minimum=2**20)

    if kind == "cuda":
        return whisper.load_model(name, device=kind, download_root=str(MODELS_DIR))
    # Apple's GPU has no sparse tensors and no float64. Whisper uses one of each to time
    # the words, so keep those two pieces on the CPU.
    model = whisper.load_model(name, device="cpu", download_root=str(MODELS_DIR))
    heads = model.alignment_heads
    del model.alignment_heads
    model.to(kind)
    model.alignment_heads = heads
    timing = sys.modules["whisper.timing"]
    timing.dtw = lambda x: timing.dtw_cpu(x.float().cpu().double().numpy())
    return model


def transcribe(vocals_path, language, on_step, on_progress, model="large-v2", beam=None):
    """beam: how many readings of each line are compared. None takes the first one, which is faster."""
    import soundfile as sf
    import soxr
    import torch
    import whisper

    x, sr = sf.read(vocals_path, dtype="float32", always_2d=True)
    x = soxr.resample(x.mean(axis=1), sr, RATE).astype(np.float32)
    level = loudness(x)
    if not len(level) or np.percentile(level, 95) < 1e-3:
        raise LyricsError("No singing was found in this song.")
    kind = device.kind()
    if not kind:
        raise LyricsError("No GPU available, so lyrics cannot be transcribed.")
    on_step("Loading lyrics model")
    model = load_model(model, kind, on_step, on_progress)
    half = kind == "cuda"  # half precision is not dependable on Apple GPUs
    if language == "auto":
        clip = whisper.pad_or_trim(torch.from_numpy(busiest_window(x)).to(kind))
        mel = whisper.log_mel_spectrogram(clip, model.dims.n_mels)
        _, odds = model.detect_language(mel.half() if half else mel)
        language = max(odds, key=odds.get)
    on_step("Listening to the vocals")

    sys.modules["whisper.transcribe"].tqdm = SimpleNamespace(tqdm=progress.reporter(on_progress))
    result = model.transcribe(
        x, language=language, word_timestamps=True, fp16=half, beam_size=beam,
        clip_timestamps=sung_stretches(level),  # starting on silence makes Whisper skip the first lines
        condition_on_previous_text=False,  # avoids getting stuck repeating a line
        verbose=False,
    )
    lines = to_lines(result["segments"], level)
    if not lines:
        raise LyricsError("No words could be recognized in this song.")
    return {"text": to_lrc(lines), "language": language}


# ---------- online ----------

def parse_results(records, duration):
    found = []
    for r in records:
        text = r.get("syncedLyrics") or r.get("plainLyrics")
        if text:
            found.append({"title": r.get("trackName") or "", "artist": r.get("artistName") or "",
                          "album": r.get("albumName") or "", "duration": r.get("duration") or 0,
                          "timed": bool(r.get("syncedLyrics")), "text": text})
    return sorted(found, key=lambda r: abs(r["duration"] - duration))


def search(query, duration):
    """Search LRCLIB. Only the query text is sent."""
    url = "https://lrclib.net/api/search?" + urllib.parse.urlencode({"q": query})
    request = urllib.request.Request(url, headers={"User-Agent": "lyrics-client/1.0"})
    try:
        with urllib.request.urlopen(request, timeout=20) as r:
            return parse_results(json.load(r), duration)
    except urllib.error.HTTPError as e:
        if e.code == 429:
            raise LyricsError("The lyrics site is asking to slow down. Try again in a minute.") from e
        raise LyricsError(f"The lyrics site answered with an error ({e.code}).") from e
    except (OSError, ValueError) as e:
        raise LyricsError("The lyrics site could not be reached.") from e
