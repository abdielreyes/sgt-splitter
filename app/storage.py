"""What takes up space, and what can be deleted without losing anything of the user's.

Songs, stems, notes and lyrics are only measured here, never deleted.
"""
import shutil
import tempfile
import time
from pathlib import Path

from .paths import DATA, HOME, MODELS

# Every model the app can use today. They are downloaded again when needed.
KNOWN = {
    "roformer": ("BS-Roformer SW", "Balanced and Best splitting", ["BS-Roformer-SW.ckpt", "BS-Roformer-SW.yaml"]),
    "demucs6": ("Demucs, 6 stems", "Fast splitting", ["5c90dfd2-34c22ccb.th", "htdemucs_6s.yaml"]),
    "demucs4": ("Demucs, 4 stems", "Fast splitting without guitar and piano", ["955717e8-8726e21a.th", "htdemucs.yaml"]),
    "large-v2": ("Whisper large-v2", "Balanced and Best lyrics", ["large-v2.pt"]),
    "turbo": ("Whisper turbo", "Fast lyrics", ["large-v3-turbo.pt"]),
}
MODEL_FILES = {".ckpt", ".th", ".pt", ".onnx", ".yaml"}
KEEP_SECONDS = 3600  # younger temporary files may belong to a download being prepared


def size(path):
    try:
        if path.is_dir():
            return sum(size(f) for f in path.iterdir())
        return path.stat().st_size
    except OSError:  # deleted meanwhile
        return 0


def unused_models():
    """Models of earlier versions, and downloads that were cut short."""
    if not MODELS.exists():
        return []
    known = {name for _, _, files in KNOWN.values() for name in files}
    return [f for f in MODELS.iterdir() if f.is_file() and f.name not in known
            and (f.suffix in MODEL_FILES or f.suffix in (".tmp", ".part"))]


def leftovers():
    """Pieces of work that was interrupted, and what the installation no longer needs."""
    old = time.time() - KEEP_SECONDS
    found = [f for pattern in ("*/*.new", "*/*.tmp", "*/*.part") for f in DATA.glob(pattern)]
    found += [d for d in Path(tempfile.gettempdir()).glob("sgt-splitter-*") if d.is_dir()]
    found = [f for f in found if f.stat().st_mtime < old]
    if HOME.joinpath("installed").exists() and HOME.joinpath("cache").is_dir():  # the launcher's download cache
        found.append(HOME / "cache")
    return found


def files_of(item):
    if item == "unused":
        return unused_models()
    if item == "leftovers":
        return leftovers()
    return [MODELS / name for name in KNOWN[item][2] if (MODELS / name).exists()]


def report():
    items = [{"id": "unused", "name": "AI models of earlier versions", "note": "Not used any more", "safe": True},
             {"id": "leftovers", "name": "Temporary files", "note": "Left by interrupted work", "safe": True}]
    items += [{"id": k, "name": name, "note": f"{use}. Downloads again when needed", "safe": False}
              for k, (name, use, _) in KNOWN.items()]
    for item in items:
        item["bytes"] = sum(map(size, files_of(item["id"])))
    return {"songs": size(DATA), "free": shutil.disk_usage(HOME).free, "items": [i for i in items if i["bytes"]]}


def clean(items):
    """Delete the chosen items. Returns the bytes freed."""
    freed = 0
    for item in items:
        for f in files_of(item):
            n = size(f)
            shutil.rmtree(f, ignore_errors=True) if f.is_dir() else f.unlink(missing_ok=True)
            freed += n - size(f) if f.exists() else n
    return freed
