"""Download the audio of a single YouTube video."""
import re
from urllib.parse import parse_qs, urlsplit

from .paths import COOKIES  # optional: exported by the user, for when YouTube asks to sign in

MAX_SECONDS = 20 * 60
HOSTS = {"youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com"}


class LinkError(Exception):
    pass


def video_id(url):
    """Return the video id of a YouTube link, or None. Playlist parts are ignored."""
    url = url.strip()
    try:
        parts = urlsplit(url if "://" in url else "https://" + url)
        host = parts.hostname
    except ValueError:
        return None
    if parts.scheme not in ("http", "https"):
        return None
    path = parts.path.strip("/").split("/")
    if host in ("youtu.be", "www.youtu.be"):
        found = path[0]
    elif host in HOSTS and path[0] == "watch":
        found = parse_qs(parts.query).get("v", [""])[0]
    elif host in HOSTS and path[0] in ("shorts", "live", "embed") and len(path) > 1:
        found = path[1]
    else:
        return None
    return found if re.fullmatch(r"[\w-]{11}", found, re.ASCII) else None


def explain(reason):
    if "not a bot" not in reason:
        return f"YouTube download failed: {reason}"
    if COOKIES.exists():
        return "YouTube rejected the session in cookies.txt. Export it again."
    return ("YouTube is blocking anonymous downloads from your connection. Turn off any VPN or try later, "
            "or add a cookies.txt file (see README).")


def download(vid, folder, on_progress):
    """Save the best audio track as original.<ext>. Returns (file name, title)."""
    import yt_dlp

    def hook(d):
        total = d.get("total_bytes") or d.get("total_bytes_estimate")
        if d["status"] == "downloading" and total:
            on_progress(min(1.0, d["downloaded_bytes"] / total))

    options = {
        "format": "bestaudio/best",
        "outtmpl": str(folder / "original.%(ext)s"),
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
        "color": "never",
        "max_filesize": 500 * 2**20,
        "js_runtimes": {"deno": {}, "node": {}},  # YouTube needs one of these
        "progress_hooks": [hook],
    }
    if COOKIES.exists():
        options["cookiefile"] = str(COOKIES)
    try:
        with yt_dlp.YoutubeDL(options) as ydl:
            info = ydl.extract_info(f"https://www.youtube.com/watch?v={vid}", download=False)
            if info.get("is_live") or not info.get("duration"):
                raise LinkError("Live streams cannot be split.")
            if info["duration"] > MAX_SECONDS:
                raise LinkError(f"This video is longer than {MAX_SECONDS // 60} minutes.")
            info = ydl.process_ie_result(info, download=True)
    except yt_dlp.utils.DownloadError as e:
        reason = re.sub(r"^ERROR: (\[youtube\] \S+: )?", "", str(e))
        raise LinkError(explain(reason)) from e
    except yt_dlp.cookies.CookieLoadError as e:
        raise LinkError("cookies.txt could not be read. Export it again in Netscape format.") from e
    files = [f for f in folder.glob("original.*") if f.suffix != ".part"]
    if not files:
        raise LinkError("YouTube download failed: no audio was saved.")
    return files[0].name, info.get("title") or vid
