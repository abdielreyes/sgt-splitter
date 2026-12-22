"""Transcribe a file on the GPU. Arguments: audio file, optional Whisper model (default: the app's)."""
import sys
import time

from app import device, lyrics, options


def main():
    print("GPU:", device.name())
    chosen = {**options.LYRICS["balanced"], **({"model": sys.argv[2]} if len(sys.argv) > 2 else {})}
    start = time.time()
    result = lyrics.transcribe(sys.argv[1], "auto", print, lambda p: None, **chosen)
    print(f"{chosen['model']}, language {result['language']}, {time.time() - start:.0f}s")
    print(result["text"])


if __name__ == "__main__":
    main()
