"""Transcribe a file on the GPU. Arguments: audio file, optional Whisper model (default: the app's)."""
import sys
import time

from app import device, lyrics


def main():
    print("GPU:", device.name())
    lyrics.MODEL = sys.argv[2] if len(sys.argv) > 2 else lyrics.MODEL
    start = time.time()
    result = lyrics.transcribe(sys.argv[1], "auto", print, lambda p: None)
    print(f"{lyrics.MODEL}, language {result['language']}, {time.time() - start:.0f}s")
    print(result["text"])


if __name__ == "__main__":
    main()
