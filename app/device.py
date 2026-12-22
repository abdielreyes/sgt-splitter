"""Which GPU to use: "cuda" (AMD through ROCm, or NVIDIA) or "mps" (Apple Silicon).

Import torch only through functions here or inside tasks: the web server itself
never loads it (see worker.py).
"""
import os
import platform
import subprocess

os.environ.setdefault("MIOPEN_LOG_LEVEL", "3")  # hide harmless AMD workspace warnings
# Apple: run the few operations Metal lacks on the CPU instead of failing. Read when torch is imported.
os.environ.setdefault("PYTORCH_ENABLE_MPS_FALLBACK", "1")


def kind():
    """"cuda", "mps" or None. ROCm builds of PyTorch also call their device "cuda"."""
    import torch

    if torch.cuda.is_available():
        return "cuda"
    if torch.backends.mps.is_available():
        return "mps"
    return None


def name():
    """Name to show to the user, or None without a usable GPU."""
    import torch

    k = kind()
    if k == "cuda":
        return torch.cuda.get_device_name(0)
    if k == "mps":
        chip = subprocess.run(["sysctl", "-n", "machdep.cpu.brand_string"], capture_output=True, text=True).stdout.strip()
        return chip or f"Apple GPU ({platform.machine()})"
    return None


def memory_gb():
    """GPU memory in GB: the peak on cuda, the current amount on mps (it keeps no peak)."""
    import torch

    used = torch.cuda.max_memory_allocated() if kind() == "cuda" else torch.mps.driver_allocated_memory()
    return used / 2**30


def total_memory_gb():
    """Memory the GPU can use. On a Mac it is shared with the system, so count about two thirds."""
    import torch

    if kind() == "cuda":
        return torch.cuda.get_device_properties(0).total_memory / 2**30
    return torch.mps.recommended_max_memory() / 2**30
