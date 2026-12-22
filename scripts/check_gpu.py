"""Prove that a real split runs on the GPU. Optional arguments: an audio file, and fast, balanced or best."""
import sys
import time

import numpy as np

from app import audio, device, options, separation


def main():
    name = device.name()
    if not name:
        sys.exit("FAIL: PyTorch cannot see a GPU")
    import torch

    print(f"torch {torch.__version__} on {name} ({device.kind()})")
    if len(sys.argv) > 1:
        mix = audio.decode(sys.argv[1])
    else:
        t = np.arange(audio.SR * 30) / audio.SR
        mix = np.stack([0.3 * np.sin(2 * np.pi * f * t) for f in (220, 330)], axis=1).astype(np.float32)
    settings = options.split_settings(options.INSTRUMENTS, sys.argv[2] if len(sys.argv) > 2 else "balanced")
    separation.load(settings)  # download and load outside the timing
    start = time.time()
    stems = separation.split(mix, settings)
    took = time.time() - start
    memory = device.memory_gb()
    residual = np.sqrt(np.mean((sum(stems.values()) - mix) ** 2)) / np.sqrt(np.mean(mix**2))
    print(f"{len(mix) / audio.SR:.0f}s of audio, {settings['quality']} -> {list(stems)} in {took:.1f}s, GPU memory {memory:.2f} GB")
    print(f"stem sum differs from original by {20 * np.log10(residual + 1e-9):.1f} dB")
    if memory < 0.05:
        sys.exit("FAIL: the model did not use GPU memory")
    if not residual < 0.1:  # also catches NaN
        sys.exit("FAIL: the stems do not add up to the original")
    print("OK")


if __name__ == "__main__":
    main()
