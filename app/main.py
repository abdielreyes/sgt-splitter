import json
import queue
import re
import shutil
import tempfile
import threading
import time
import traceback
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import FastAPI, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.background import BackgroundTask
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import audio, lyrics, worker, youtube
from .paths import DATA
from .separation import MODES

EXTENSIONS = {".mp3", ".wav", ".flac", ".m4a", ".aac", ".ogg", ".aif", ".aiff"}
MAX_BYTES = 500 * 2**20

jobs = {}
exports = {}  # progress of downloads being prepared, by the token the page chose
lock = threading.Lock()
work = queue.Queue()  # (function, song), run one at a time so tasks never share the GPU
gpu = None  # name of the GPU, or None
busy = None  # id of the finished song whose files are being read by a task


def save(job):
    folder = DATA / job["id"]
    tmp = folder / "job.tmp"
    tmp.write_text(json.dumps(job), encoding="utf-8")
    tmp.replace(folder / "job.json")


def update(job, **values):
    with lock:
        job.update(values)
        save(job)


def process(job):
    folder = DATA / job["id"]
    if job.get("video") and not job.get("source"):
        update(job, status="working", step="Downloading from YouTube")
        source, title = youtube.download(job["video"], folder, lambda p: job.update(progress=round(p, 3)))
        update(job, source=source, title=title, progress=0)
    update(job, status="working")

    def report(message):
        if "step" in message:
            update(job, progress=0, **message)
        else:
            job.update(message)

    result = worker.run_with_retry(["split", folder, job["mode"], job["source"]], report)
    update(job, status="done", step="", progress=1, analysis="pending", **result)
    analyze(job)


def analyze(job):
    """Find beats and chords. A failure here leaves the stems usable."""
    global busy
    with lock:
        if job["id"] not in jobs:
            return  # deleted while waiting
        busy = job["id"]
    folder = DATA / job["id"]
    try:
        result = worker.run_with_retry(["analyze", folder, job["tuning"] or 0, *job["stems"]],
                                       lambda m: job.update(analysis_progress=m.get("progress", 0)))
        (folder / "analysis.json").write_text(json.dumps(result), encoding="utf-8")
        update(job, analysis="done", bpm=result["bpm"])
    except Exception:
        traceback.print_exc()
        update(job, analysis="error")
    finally:
        busy = None


def detect_lyrics(job):
    """Transcribe the vocals. The result is offered to the user, never written over their text."""
    global busy
    with lock:
        if job["id"] not in jobs:
            return
        busy = job["id"]
    folder = DATA / job["id"]
    state = job["lyrics"]
    try:
        state.update(state="working")
        result = worker.run_with_retry(["lyrics", folder, state["language"]],
                                       lambda m: state.update({"progress": 0, **m}))
        (folder / "lyrics_ai.txt").write_text(result["text"], encoding="utf-8")
        update(job, lyrics={"state": "done", "language": result["language"]})
    except Exception as e:
        traceback.print_exc()
        update(job, lyrics={"state": "error", "error": str(e) or type(e).__name__})
    finally:
        busy = None


def work_loop():
    while True:
        task, job = work.get()
        try:
            task(job)
        except Exception as e:  # keep serving the queue; the message is shown in the UI
            traceback.print_exc()
            update(job, status="error", step="", error=str(e) or type(e).__name__)


@asynccontextmanager
async def lifespan(app):
    global gpu
    try:
        gpu = worker.run(["gpu"], stall=60)
    except (worker.TaskError, worker.Crashed) as e:
        print("GPU check failed:", e)
    DATA.mkdir(parents=True, exist_ok=True)
    for f in DATA.glob("*/job.json"):
        job = json.loads(f.read_text(encoding="utf-8"))
        jobs[job["id"]] = job
        if job["status"] in ("queued", "working"):
            update(job, status="queued", step="Waiting", progress=0)  # interrupted: start over
            work.put((process, job))
        elif job["status"] == "done" and job.get("analysis", "pending") == "pending":
            update(job, analysis="pending")  # split by an older version, or interrupted
            work.put((analyze, job))
        if job.get("lyrics", {}).get("state") in ("queued", "working"):
            update(job, lyrics={})
    threading.Thread(target=work_loop, daemon=True).start()
    yield


app = FastAPI(title="Sgt. Splitter", lifespan=lifespan)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])


@app.middleware("http")
async def same_origin_only(request: Request, call_next):
    """Stop other websites open in the browser from adding or deleting songs."""
    origin = request.headers.get("origin")
    if request.method not in ("GET", "HEAD") and origin and urlsplit(origin).netloc != request.headers.get("host"):
        return JSONResponse({"detail": "Cross-site request blocked"}, 403)
    response = await call_next(request)
    if not request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-cache"
    return response


def get_job(job_id, done=False):
    job = jobs.get(job_id)
    if not job:
        raise HTTPException(404, "Song not found")
    if done and job["status"] != "done":
        raise HTTPException(409, "This song is not ready yet")
    return job


@app.get("/api/status")
def status():
    return {"gpu": gpu}


@app.get("/api/jobs")
def list_jobs():
    return sorted(jobs.values(), key=lambda j: -j["created"])


def check_can_split(mode):
    if not gpu:
        raise HTTPException(503, "No GPU available, so splitting is disabled.")
    if mode not in MODES:
        raise HTTPException(400, "Unknown mode")


def enqueue(job_id, **values):
    job = {"id": job_id, "status": "queued", "step": "Waiting", "progress": 0, "created": time.time(), **values}
    save(job)
    jobs[job_id] = job
    work.put((process, job))
    return job


@app.post("/api/links")
def create_job_from_link(url: str = Form(...), mode: str = Form("4")):
    check_can_split(mode)
    video = youtube.video_id(url)
    if not video:
        raise HTTPException(400, "That is not a link to a YouTube video")
    job_id = uuid.uuid4().hex
    (DATA / job_id).mkdir(parents=True)
    return enqueue(job_id, title=f"youtu.be/{video}", mode=mode, video=video)


@app.post("/api/jobs")
def create_job(file: UploadFile = File(...), mode: str = Form("4")):
    check_can_split(mode)
    name = Path(file.filename or "song")
    ext = name.suffix.lower()
    if ext not in EXTENSIONS:
        raise HTTPException(400, f"Unsupported file type {ext or '(none)'}. Use MP3, WAV, FLAC, M4A, OGG or AIFF.")
    if file.size and file.size > MAX_BYTES:
        raise HTTPException(413, "File is larger than 500 MB")
    job_id = uuid.uuid4().hex
    folder = DATA / job_id
    folder.mkdir(parents=True)
    with open(folder / f"original{ext}", "wb") as f:
        shutil.copyfileobj(file.file, f)
    return enqueue(job_id, title=name.stem, mode=mode, source=f"original{ext}")


@app.get("/api/jobs/{job_id}")
def read_job(job_id: str):
    return get_job(job_id)


@app.post("/api/jobs/{job_id}/retry")
def retry_job(job_id: str):
    job = get_job(job_id)
    check_can_split(job["mode"])
    with lock:
        if job["status"] != "error":
            raise HTTPException(409, "Only failed songs can be retried")
        if not job.get("source"):
            for leftover in (DATA / job_id).glob("original.*"):
                leftover.unlink()
        job.pop("error", None)
        job.update(status="queued", step="Waiting", progress=0)
        save(job)
    work.put((process, job))
    return job


class Text(BaseModel):
    notes: str = Field("", max_length=200_000)
    lyrics: str = Field("", max_length=200_000)


@app.get("/api/jobs/{job_id}/text")
def read_text(job_id: str):
    get_job(job_id)
    f = DATA / job_id / "text.json"
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else Text().model_dump()


@app.put("/api/jobs/{job_id}/text")
def write_text(job_id: str, text: Text):
    get_job(job_id)
    with lock:
        tmp = DATA / job_id / "text.tmp"
        tmp.write_text(text.model_dump_json(), encoding="utf-8")
        tmp.replace(DATA / job_id / "text.json")
    return {"ok": True}


@app.post("/api/jobs/{job_id}/lyrics")
def start_lyrics(job_id: str, language: str = Form("auto")):
    job = get_job(job_id, done=True)
    if not gpu:
        raise HTTPException(503, "No GPU available, so lyrics cannot be transcribed.")
    if language not in lyrics.LANGUAGES:
        raise HTTPException(400, "Unknown language")
    if job.get("lyrics", {}).get("state") in ("queued", "working"):
        raise HTTPException(409, "Already transcribing this song")
    update(job, lyrics={"state": "queued", "step": "Waiting", "progress": 0, "language": language})
    work.put((detect_lyrics, job))
    return job["lyrics"]


@app.get("/api/jobs/{job_id}/lyrics")
def read_lyrics(job_id: str):
    state = dict(get_job(job_id).get("lyrics", {}))
    if state.get("state") == "done":
        state["text"] = (DATA / job_id / "lyrics_ai.txt").read_text(encoding="utf-8")
    return state


@app.delete("/api/jobs/{job_id}/lyrics")
def dismiss_lyrics(job_id: str):
    """The user has used or discarded the transcription."""
    job = get_job(job_id)
    if job.get("lyrics", {}).get("state") in ("done", "error"):
        update(job, lyrics={})
    return {"ok": True}


@app.get("/api/jobs/{job_id}/lyrics/search")
def search_lyrics(job_id: str, q: str = Query(min_length=2, max_length=200)):
    job = get_job(job_id, done=True)
    try:
        return lyrics.search(q, job["duration"])
    except lyrics.LyricsError as e:
        raise HTTPException(502, str(e))


@app.delete("/api/jobs/{job_id}")
def delete_job(job_id: str):
    job = get_job(job_id)
    if job["status"] in ("queued", "working"):
        raise HTTPException(409, "Wait until this song has finished")
    with lock:
        if busy == job_id:
            raise HTTPException(409, "Still detecting chords or lyrics. Try again when it finishes")
        shutil.rmtree(DATA / job["id"])
        del jobs[job_id]
    return {"ok": True}


@app.get("/api/jobs/{job_id}/analysis")
def read_analysis(job_id: str):
    job = get_job(job_id, done=True)
    if job.get("analysis") != "done":
        return {"state": job.get("analysis", "pending"), "progress": job.get("analysis_progress", 0)}
    return {"state": "done", **json.loads((DATA / job_id / "analysis.json").read_text(encoding="utf-8"))}


@app.get("/api/jobs/{job_id}/stems/{stem}")
def read_stem(job_id: str, stem: str):
    job = get_job(job_id, done=True)
    if stem not in job["stems"]:
        raise HTTPException(404, "Stem not found")
    return FileResponse(DATA / job_id / f"{stem}.flac", media_type="audio/flac")


@app.get("/api/exports/{token}")
def export_progress(token: str):
    return {"progress": exports.get(token)}


@app.get("/api/jobs/{job_id}/export")
def export(job_id: str, kind: str = Query(pattern="^(stem|zip|mix)$"), fmt: str = Query("wav", pattern="^(wav|mp3)$"),
           cents: float = Query(0, ge=-200, le=200), stem: str = "", gains: str = "",
           token: str = Query("", pattern="^[a-z0-9-]{0,40}$")):
    """gains is 'vocals:0.8,drums:1' and is used for kind=mix."""
    job = get_job(job_id, done=True)
    folder = DATA / job_id
    title = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", job["title"]).strip(" .") or "song"
    suffix = f" ({cents:+.1f} cents)" if abs(cents) >= 0.05 else ""
    if kind == "mix":
        try:
            levels = [(k, float(v)) for k, v in (p.split(":") for p in gains.split(","))]
        except ValueError:
            raise HTTPException(400, "Bad mixer levels")
        if any(k not in job["stems"] or not 0 <= v <= 4 for k, v in levels):
            raise HTTPException(400, "Bad mixer levels")
        if not any(v for _, v in levels):
            raise HTTPException(400, "Everything is muted, so there is nothing to download")
    elif kind == "stem" and stem not in job["stems"]:
        raise HTTPException(404, "Stem not found")

    def report(share):
        if token:
            exports[token] = round(share, 3)

    report(0)
    tmp = Path(tempfile.mkdtemp(prefix="sgt-splitter-"))
    try:
        if kind == "zip":
            out, name = tmp / "out.zip", f"{title} - stems{suffix}.zip"
            audio.export_zip([folder / f"{s}.flac" for s in job["stems"]], cents, fmt, out, tmp, title, report)
        else:
            if kind == "stem":
                levels = [(stem, 1.0)]
            out, name = tmp / f"out.{fmt}", f"{title} - {stem if kind == 'stem' else 'mix'}{suffix}.{fmt}"
            audio.export_mix([(folder / f"{s}.flac", g) for s, g in levels if g], cents, fmt, out, report)
    except BaseException:
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    finally:
        exports.pop(token, None)
    return FileResponse(out, filename=name, background=BackgroundTask(shutil.rmtree, tmp, ignore_errors=True))


app.mount("/", StaticFiles(directory=Path(__file__).parent / "static", html=True))
