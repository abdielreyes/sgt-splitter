"""Demucs separation on the GPU. Never falls back to the CPU."""
import logging
from types import SimpleNamespace

from . import audio, device, progress
from .paths import MODELS as MODELS_DIR

MODES = {
    "4": {"model": "htdemucs_ft.yaml", "passes": 4},  # four fine-tuned models, one pass each
    "6": {"model": "htdemucs_6s.yaml", "passes": 1},
}
ORDER = ["vocals", "drums", "bass", "guitar", "piano", "other"]
HEADROOM = 0.25

_separator = None
_loaded = None


class NoGpuError(RuntimeError):
    pass


def load(mode, on_download_start=lambda: None, on_download=lambda p: None):
    global _separator, _loaded
    if not device.kind():
        raise NoGpuError("No GPU available to PyTorch. Update the graphics driver and run the setup script again.")
    if _loaded != mode:
        from audio_separator.separator import Separator, separator as engine

        engine.tqdm = progress.reporter(on_download, on_download_start, minimum=2**20)

        MODELS_DIR.mkdir(parents=True, exist_ok=True)
        _separator, _loaded = None, None
        sep = Separator(
            log_level=logging.WARNING,
            model_file_dir=str(MODELS_DIR),
            normalization_threshold=1.0,
            demucs_params={"segment_size": "Default", "shifts": 1, "overlap": 0.25, "segments_enabled": True},
        )
        sep.load_model(MODES[mode]["model"])
        if sep.torch_device.type != device.kind():
            raise NoGpuError(f"The engine picked {sep.torch_device} instead of the GPU.")
        _separator, _loaded = sep, mode
    return _separator


def split(mix, mode, on_progress):
    """Split float stereo frames into {stem name: frames}."""
    from audio_separator.separator.uvr_lib_v5.demucs import apply

    sep = load(mode)
    passes, done = MODES[mode]["passes"], 0

    def track(chunks):
        # The engine wraps each pass over the song in tqdm; use that for progress.
        nonlocal done
        for i, chunk in enumerate(chunks):
            yield chunk
            on_progress(min(1.0, (done + (i + 1) / len(chunks)) / passes))
        done += 1

    original = apply.tqdm
    apply.tqdm = SimpleNamespace(tqdm=track)
    try:
        # The engine normalizes any stem peaking above 1.0 by itself, which would
        # change the balance between stems. Feed it a quieter mix and undo that here.
        raw = sep.separate_numpy(mix * HEADROOM, audio.SR)
    finally:
        apply.tqdm = original
    stems = {k.lower(): v / HEADROOM for k, v in raw.items()}
    return {k: stems[k] for k in ORDER if k in stems}
