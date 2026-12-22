"""Decoding, tuning detection, varispeed and export rendering."""
import subprocess
import zipfile

import librosa
import numpy as np
import soundfile as sf
import soxr

SR = 44100
FORMATS = {"wav": "wav", "wav32": "wav", "flac": "flac", "mp3": "mp3"}  # file extensions


class AudioError(Exception):
    pass


def decode(path):
    """Decode any audio file to float32 stereo frames at 44.1 kHz."""
    out = subprocess.run(
        ["ffmpeg", "-v", "error", "-nostdin", "-i", str(path), "-map", "0:a:0",
         "-f", "f32le", "-ac", "2", "-ar", str(SR), "pipe:1"],
        capture_output=True,
    )
    data = np.frombuffer(out.stdout[: len(out.stdout) // 8 * 8], dtype="<f4").reshape(-1, 2)
    if out.returncode or len(data) < SR:
        raise AudioError("Could not read this file as audio (or it is shorter than 1 second).")
    return data.copy()


def rate_from_cents(cents):
    return 2.0 ** (cents / 1200)


def detect_tuning(stems):
    """Estimated frequency of A4 in Hz, or None if nothing is pitched.

    Only the distance to the nearest semitone can be measured, so the result
    always lies within +/-50 cents of 440.
    """
    pitched = [v for k, v in stems.items() if k not in ("drums", "vocals")] or list(stems.values())
    mono = sum(pitched).mean(axis=1)
    middle, half = len(mono) // 2, 45 * SR
    mono = mono[max(0, middle - half): middle + half]
    if np.abs(mono).max() < 1e-3:
        return None
    pitches, mags = librosa.piptrack(y=mono, sr=SR, n_fft=8192, hop_length=4096, fmin=100, fmax=2000)
    voiced = pitches > 0
    if not voiced.any():
        return None
    strong = voiced & (mags >= np.median(mags[voiced]))
    p, w = pitches[strong], mags[strong]
    # Weighted circular mean: a song sitting near +/-50 cents does not average to 0.
    phase = 2 * np.pi * 12 * np.log2(p / 440.0)
    deviation = np.angle(np.sum(w * np.exp(1j * phase))) / (2 * np.pi)
    return round(float(440.0 * 2 ** (deviation / 12)), 2)


def varispeed(x, cents):
    """Tape-style speed change: pitch and duration move together."""
    if abs(cents) < 0.01:
        return x
    return soxr.resample(x, SR * rate_from_cents(cents), SR, quality="VHQ")


def fit(tracks):
    """Lower all tracks by one shared gain, only if any of them would clip."""
    peak = max(float(np.abs(t).max()) for t in tracks)
    return [t * (0.999 / peak) for t in tracks] if peak > 0.999 else tracks


def write(path, x, fmt):
    if fmt != "mp3":
        sf.write(path, x, SR, format="FLAC" if fmt == "flac" else "WAV", subtype="FLOAT" if fmt == "wav32" else "PCM_24")
        return
    out = subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-f", "f32le", "-ar", str(SR), "-ac", "2", "-i", "pipe:0",
         "-c:a", "libmp3lame", "-b:a", "320k", "-f", "mp3", str(path)],
        input=x.astype("<f4").tobytes(), capture_output=True,
    )
    if out.returncode:
        raise AudioError("MP3 export failed: " + out.stderr.decode(errors="replace")[-300:])


def read_stem(path):
    return sf.read(path, dtype="float32", always_2d=True)[0]


def export_mix(paths_and_gains, cents, fmt, out, on_progress=lambda p: None):
    mix = 0
    for i, (path, gain) in enumerate(paths_and_gains):
        mix = mix + read_stem(path) * gain
        on_progress(0.5 * (i + 1) / len(paths_and_gains))
    mix = varispeed(mix, cents)
    on_progress(0.75)
    write(out, fit([mix])[0], fmt)


def export_zip(paths, cents, fmt, out, workdir, prefix, on_progress=lambda p: None):
    tracks = []
    for i, path in enumerate(paths):
        tracks.append(varispeed(read_stem(path), cents))
        on_progress(0.5 * (i + 1) / len(paths))
    tracks = fit(tracks)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_STORED) as z:
        for i, (path, track) in enumerate(zip(paths, tracks)):
            tmp = workdir / path.stem
            write(tmp, track, fmt)
            z.write(tmp, f"{prefix} - {path.stem}.{FORMATS[fmt]}")
            on_progress(0.5 + 0.5 * (i + 1) / len(paths))
