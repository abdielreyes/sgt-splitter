"""Splitting a song into instruments on the GPU. Never falls back to the CPU."""
import logging
import sys
from types import SimpleNamespace

import numpy as np

from . import audio, device, progress
from .options import INSTRUMENTS, ORDER
from .paths import MODELS as MODELS_DIR

MODELS = {
    "roformer": "BS-Roformer-SW.ckpt",
    "demucs4": "htdemucs.yaml",
    "demucs6": "htdemucs_6s.yaml",
}
HEADROOM = 0.25
# Roformer listens to 9.3 s at a time, which needs 4 GB. Shorter windows need far less memory.
WINDOWS = [(5.5, 801), (2.5, 401), (0, 256)]  # GB of GPU memory, frames

_separator = None
_loaded = None


class NoGpuError(RuntimeError):
    pass


def skip_diffq():
    """The engine imports diffq, which only compressed models need. We use none, it has a noncommercial
    license and needs a compiler on some systems, so give the engine an empty stand-in."""
    names = ("DiffQuantizer", "UniformQuantizer", "restore_quantized_state")
    sys.modules["diffq"] = SimpleNamespace(**dict.fromkeys(names))


def model_for(settings):
    if settings["engine"] == "roformer":
        return "roformer"
    return "demucs6" if {"guitar", "piano"} & set(settings["stems"]) else "demucs4"


def load(settings, on_download_start=lambda: None, on_download=lambda p: None, full_precision=False):
    global _separator, _loaded
    kind = device.kind()
    if not kind:
        raise NoGpuError("No GPU available to PyTorch. Update the graphics driver and run the setup script again.")
    model, overlap = model_for(settings), settings["overlap"]
    key = (model, overlap, settings["passes"], full_precision)
    if _loaded != key:
        skip_diffq()
        from audio_separator.separator import Separator, separator as engine

        engine.tqdm = progress.reporter(on_download, on_download_start, minimum=2**20)

        MODELS_DIR.mkdir(parents=True, exist_ok=True)
        _separator, _loaded = None, None
        window = next(frames for gb, frames in WINDOWS if device.total_memory_gb() >= gb)
        sep = Separator(
            log_level=logging.WARNING,
            model_file_dir=str(MODELS_DIR),
            normalization_threshold=1.0,
            use_native_fp16=model == "roformer" and not full_precision,  # twice as fast, same result
            demucs_params={"segment_size": "Default", "shifts": settings["passes"], "overlap": 1 - 1 / overlap,
                           "segments_enabled": True},
            mdxc_params={"segment_size": window, "override_model_segment_size": window != 801, "batch_size": 1,
                         "overlap": overlap, "pitch_shift": 0},
        )
        sep.load_model(MODELS[model])
        if sep.torch_device.type != kind:
            raise NoGpuError(f"The engine picked {sep.torch_device} instead of the GPU.")
        _separator, _loaded = sep, key
    return _separator


def variants(mix, passes):
    """The same music presented differently, and how to undo it. Averaging the answers cancels part of the errors."""
    yield mix, lambda x: x
    if passes > 1:
        yield -mix[:, ::-1], lambda x: -x[:, ::-1]
    if passes > 2:
        pad = 3 * audio.SR  # moves the window borders to other places in the song
        yield np.pad(mix, ((pad, 0), (0, 0))), lambda x: x[pad:]


def run_model(settings, mix, on_progress):
    from audio_separator.separator.architectures import mdxc_separator
    from audio_separator.separator.uvr_lib_v5.demucs import apply

    model = model_for(settings)
    sep = load(settings)
    inputs = list(variants(mix * HEADROOM, settings["passes"] if model == "roformer" else 1))
    # Demucs repeats by itself, once per shift; each repetition goes over the whole song.
    rounds = len(inputs) if model == "roformer" else settings["passes"]
    done = 0

    def track(chunks):
        # The engines wrap each pass over the song in tqdm; use that for progress.
        nonlocal done
        for i, chunk in enumerate(chunks):
            yield chunk
            on_progress(min(1.0, (done + (i + 1) / len(chunks)) / rounds))
        done += 1

    originals = apply.tqdm, mdxc_separator.tqdm
    apply.tqdm, mdxc_separator.tqdm = SimpleNamespace(tqdm=track), track
    total = {}
    try:
        # The engine normalizes any stem peaking above 1.0 by itself, which would
        # change the balance between stems. Feed it a quieter mix and undo that here.
        for x, undo in inputs:
            for name, stem in sep.separate_numpy(np.ascontiguousarray(x), audio.SR).items():
                total[name.lower()] = total.get(name.lower(), 0) + undo(stem) / (HEADROOM * len(inputs))
    finally:
        apply.tqdm, mdxc_separator.tqdm = originals
    return total


def split(mix, settings, on_progress=lambda p: None):
    """Split float stereo frames into {stem name: frames}: the chosen instruments, and "other" with the rest."""
    found = run_model(settings, mix, on_progress)
    if not all(np.isfinite(x).all() for x in found.values()):  # some cards cannot do half precision
        load(settings, full_precision=True)
        found = run_model(settings, mix, on_progress)
    chosen = {k: found[k] for k in INSTRUMENTS if k in settings["stems"]}
    # The rest is what is left of the song, so nothing is lost and the stems add up to the original.
    chosen["other"] = mix - sum(chosen.values())
    return {k: chosen[k].astype(np.float32) for k in ORDER if k in chosen}
