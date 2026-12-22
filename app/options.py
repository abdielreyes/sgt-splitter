"""What the user can choose for each process. Imported by the server, so nothing heavy here."""

INSTRUMENTS = ["vocals", "drums", "bass", "guitar", "piano"]
ORDER = [*INSTRUMENTS, "other"]

# engine: which AI. overlap: how many times each moment is listened to. passes: repetitions that are averaged.
# Measured on 8 songs with known tracks (SDR in dB, time for 4 minutes of music on an RX 7800 XT):
#   fast      piano 1.0  guitar 0.2  bass  3.9  drums  8.4   16 s
#   balanced  piano 8.5  guitar 4.4  bass 10.6  drums 13.6   46 s
#   best      piano 8.6  guitar 4.6  bass 10.7  drums 13.8  150 s
# More overlap (4 or 8) gained less than 0.1 dB, so the model matters far more than its settings.
SPLIT = {
    "fast": {"engine": "demucs", "overlap": 2, "passes": 1},
    "balanced": {"engine": "roformer", "overlap": 2, "passes": 1},
    "best": {"engine": "roformer", "overlap": 2, "passes": 3},
}
RECOMMENDED = "balanced"  # the splitter itself adapts to the memory of the GPU
LYRICS = {
    "fast": {"model": "turbo", "beam": None},
    "balanced": {"model": "large-v2", "beam": None},
    "best": {"model": "large-v2", "beam": 5},
}
CHORDS = {
    "detail": {"simple", "full"},  # only major and minor, or also 7ths, sus4 and dim
    "changes": {"few", "normal", "many"},
    "tempo": {"half", "auto", "double"},
}
CHORD_DEFAULTS = {"detail": "full", "changes": "normal", "tempo": "auto"}


def split_settings(stems, quality, engine=None, overlap=None, passes=None):
    """Check the user's choice and return everything the splitter needs. Raises ValueError."""
    stems = [s for s in INSTRUMENTS if s in stems]
    if not stems:
        raise ValueError("Choose at least one instrument")
    if quality != "custom":
        if quality not in SPLIT:
            raise ValueError("Unknown quality")
        return {"stems": stems, "quality": quality, **SPLIT[quality]}
    if engine not in ("roformer", "demucs") or not 2 <= (overlap or 0) <= 8 or not 1 <= (passes or 0) <= 3:
        raise ValueError("Bad custom quality")
    return {"stems": stems, "quality": quality, "engine": engine, "overlap": overlap, "passes": passes}


def of_song(job):
    """Settings of a song. Songs from before there were settings only have a mode, "4" or "6"."""
    return job.get("split") or split_settings(INSTRUMENTS[:3 if job.get("mode") == "4" else 5], "fast")


def seconds_per_second(jobs):
    """Measured splitting time per second of music for each quality, from the latest song of each."""
    speed = {}
    for job in sorted(jobs, key=lambda j: j.get("split_at", 0)):
        if job.get("split_at") and job.get("duration") and job["split"]["quality"] != "custom":
            speed[job["split"]["quality"]] = job["split_seconds"] / job["duration"]
    return speed

