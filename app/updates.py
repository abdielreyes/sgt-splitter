"""Version, settings and the update check. The launcher installs updates when it starts (launcher/update.go)."""
import json
import os
import re
import urllib.request

from .paths import HOME

RELEASES = "https://github.com/abdielreyes/sgt-splitter/releases/latest"
API = "https://api.github.com/repos/abdielreyes/sgt-splitter/releases/latest"
VERSION = os.environ.get("SGT_SPLITTER_VERSION", "")  # set by the launcher; empty when run from source
FILE = HOME / "settings.json"
DEFAULTS = {"auto_update": True}


class UpdateError(Exception):
    pass


def numbers(version):
    """(1, 2, 0) for "v1.2.0", or None."""
    m = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)", version or "")
    return m and tuple(map(int, m.groups()))


def settings():
    try:
        saved = json.loads(FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        saved = {}
    return {k: saved.get(k, v) for k, v in DEFAULTS.items()}


def save(**values):
    tmp = FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps({**settings(), **values}), encoding="utf-8")
    tmp.replace(FILE)


def check():
    """Ask GitHub for the latest version. Nothing about the user is sent."""
    request = urllib.request.Request(API, headers={"User-Agent": "sgt-splitter"})
    try:
        with urllib.request.urlopen(request, timeout=10) as r:
            latest = json.load(r)["tag_name"]
    except (OSError, ValueError, KeyError) as e:
        raise UpdateError("Could not ask GitHub for the latest version. Try again later.") from e
    mine, theirs = numbers(VERSION), numbers(latest)
    return {"latest": latest, "newer": bool(mine and theirs and theirs > mine), "url": RELEASES}
