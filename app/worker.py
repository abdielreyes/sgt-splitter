"""Heavy work in a separate process, because GPU runtimes can crash.

A native crash in the GPU libraries ends the whole process and cannot be caught
in Python. Here it only ends the child; the web server stays up and retries.

Child:  python -m app.worker gpu | split FOLDER SETTINGS SOURCE | analyze FOLDER TUNING OPTIONS STEM...
        | lyrics FOLDER LANGUAGE OPTIONS       (settings and options are JSON)
"""
import json
import subprocess
import sys
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MARK = "@@splitter "  # tells our messages apart from anything the libraries print
STALL_SECONDS = 600


class TaskError(Exception):
    """The task failed with a message meant for the user."""


class Crashed(Exception):
    """The child died or froze without reporting anything."""


def run(args, on_message=lambda m: None, stall=STALL_SECONDS):
    """Run one task in a child process and return its result."""
    child = subprocess.Popen([sys.executable, "-X", "utf8", "-m", "app.worker", *map(str, args)], cwd=ROOT,
                             stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, text=True, encoding="utf-8")
    outcome = None
    watchdog = threading.Timer(stall, child.kill)
    watchdog.start()
    try:
        for line in child.stdout:
            if not line.startswith(MARK):
                continue
            watchdog.cancel()
            watchdog = threading.Timer(stall, child.kill)
            watchdog.start()
            message = json.loads(line[len(MARK):])
            if "result" in message or "error" in message:
                outcome = message
            else:
                on_message(message)
        child.wait()
    finally:
        watchdog.cancel()
        if child.poll() is None:
            child.kill()
    if outcome is None:
        raise Crashed(f"worker exited with code {child.returncode}")
    if "error" in outcome:
        raise TaskError(outcome["error"])
    return outcome["result"]


def run_with_retry(args, on_message=lambda m: None, attempts=3):
    for attempt in range(1, attempts + 1):
        try:
            return run(args, on_message)
        except Crashed as e:
            print(f"{args[0]} attempt {attempt}/{attempts}: {e}", file=sys.stderr, flush=True)
    raise TaskError("The GPU software crashed several times on this song. Close other GPU programs and add it again.")


# ---------- child side ----------

def send(**message):
    print(MARK + json.dumps(message), flush=True)


def split(folder, settings, source):
    import time

    import soundfile as sf

    from . import audio, separation

    folder, settings = Path(folder), json.loads(settings)
    send(step="Reading audio")
    mix = audio.decode(folder / source)
    send(step="Loading AI model")
    files = 0

    def download_started():
        nonlocal files
        files += 1
        send(step="Downloading AI model" + (f" (file {files})" if files > 1 else ""))

    separation.load(settings, download_started, lambda p: send(progress=round(p, 3)))
    send(step="Splitting on GPU")
    start = time.time()
    try:
        stems = separation.split(mix, settings, lambda p: send(progress=round(p, 3)))
    except RuntimeError as e:
        if "out of memory" not in str(e).lower():
            raise
        raise RuntimeError("The graphics card ran out of memory. Close other programs that use it, "
                           "or choose a faster quality.") from e
    seconds = round(time.time() - start, 1)
    send(step="Detecting tuning")
    tuning = audio.detect_tuning(stems)
    send(step="Saving stems")
    for i, (name, x) in enumerate(zip(stems, audio.fit(list(stems.values())))):
        send(progress=round(i / len(stems), 3))
        sf.write(folder / f"{name}.new", x, audio.SR, format="FLAC", subtype="PCM_24")
    for name in stems:  # replace the stems of an earlier split only when all the new ones are complete
        (folder / f"{name}.new").replace(folder / f"{name}.flac")
    return {"stems": list(stems), "tuning": tuning, "duration": len(mix) / audio.SR, "split_seconds": seconds}


def analyze(folder, tuning, chosen, *stems):
    from . import analysis, audio

    return analysis.analyze({s: audio.read_stem(Path(folder) / f"{s}.flac") for s in stems},
                            float(tuning) or None, lambda p: send(progress=p), **json.loads(chosen))


def lyrics(folder, language, chosen):
    from . import lyrics as engine

    return engine.transcribe(Path(folder) / "vocals.flac", language,
                             lambda s: send(step=s), lambda p: send(progress=round(p, 3)), **json.loads(chosen))


def gpu():
    from . import device

    name = device.name()
    return name and {"name": name, "kind": device.kind(), "memory_gb": round(device.total_memory_gb(), 1)}


if __name__ == "__main__":
    try:
        send(result={"split": split, "analyze": analyze, "lyrics": lyrics, "gpu": gpu}[sys.argv[1]](*sys.argv[2:]))
    except Exception as e:
        import traceback

        traceback.print_exc()
        send(error=str(e) or type(e).__name__)
