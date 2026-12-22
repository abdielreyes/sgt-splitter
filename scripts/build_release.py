"""Build the single-file launchers into dist/. Needs Go. Argument: version (default: dev)."""
import os
import subprocess
import sys
import tarfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TARGETS = {("windows", "amd64"): "Sgt-Splitter-Windows.exe", ("darwin", "arm64"): "Sgt-Splitter-Mac",
           ("linux", "amd64"): "Sgt-Splitter-Linux"}


def main():
    version = sys.argv[1] if len(sys.argv) > 1 else "dev"
    files = [ROOT / "requirements.txt", ROOT / "LICENSE.md", ROOT / "THIRD-PARTY.md", ROOT / "overrides.txt",
             *ROOT.glob("constraints-*.txt")]
    files += [f for f in (ROOT / "app").rglob("*") if f.is_file() and "__pycache__" not in f.parts]
    with zipfile.ZipFile(ROOT / "launcher" / "payload.zip", "w", zipfile.ZIP_DEFLATED) as z:
        for f in sorted(files):
            z.write(f, f.relative_to(ROOT).as_posix())
    dist = ROOT / "dist"
    dist.mkdir(exist_ok=True)
    for (system, arch), name in TARGETS.items():
        subprocess.run(["go", "build", "-trimpath", "-ldflags", f"-s -w -X main.version={version}", "-o", dist / name, "."],
                       cwd=ROOT / "launcher", check=True, env={**os.environ, "GOOS": system, "GOARCH": arch, "CGO_ENABLED": "0"})
    # Browsers drop the permission to run from a bare Mac or Linux program; an archive keeps it.
    mac = dist / "Sgt-Splitter-Mac"
    entry = zipfile.ZipInfo("Sgt-Splitter")
    entry.create_system, entry.external_attr, entry.compress_type = 3, 0o100755 << 16, zipfile.ZIP_DEFLATED
    with zipfile.ZipFile(dist / "Sgt-Splitter-Mac.zip", "w") as z:
        z.writestr(entry, mac.read_bytes())
    mac.unlink()
    linux = dist / "Sgt-Splitter-Linux"
    with tarfile.open(dist / "Sgt-Splitter-Linux.tar.gz", "w:gz") as t:
        info = tarfile.TarInfo("Sgt-Splitter")
        info.mode, info.size = 0o755, linux.stat().st_size
        with linux.open("rb") as f:
            t.addfile(info, f)
    linux.unlink()
    for f in sorted(dist.iterdir()):
        print(f.name, f"{f.stat().st_size / 2**20:.1f} MB")


if __name__ == "__main__":
    main()
