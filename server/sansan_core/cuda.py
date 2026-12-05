"""CUDA detection helpers.

CTranslate2 loads cuBLAS/cuDNN dynamically. On Windows those DLLs are not on
the default search path when they come from the ``nvidia-cublas-cu12`` and
``nvidia-cudnn-cu12`` pip packages, so they have to be registered explicitly
before the first model is created.
"""

from __future__ import annotations

import glob
import logging
import os
import subprocess
import sys

log = logging.getLogger(__name__)


def register_cuda_libraries() -> None:
    """Make the pip-installed CUDA libraries visible to CTranslate2."""
    if sys.platform == "win32":
        import site

        bases = list(site.getsitepackages())
        user_site = site.getusersitepackages()
        if isinstance(user_site, str):
            bases.append(user_site)
        for base in bases:
            for path in glob.glob(os.path.join(base, "nvidia", "*", "bin")):
                try:
                    os.add_dll_directory(path)
                except OSError:  # pragma: no cover - directory vanished
                    pass
                os.environ["PATH"] = path + os.pathsep + os.environ.get("PATH", "")
    elif sys.platform.startswith("linux"):
        import site

        for base in site.getsitepackages():
            for path in glob.glob(os.path.join(base, "nvidia", "*", "lib")):
                current = os.environ.get("LD_LIBRARY_PATH", "")
                if path not in current.split(os.pathsep):
                    os.environ["LD_LIBRARY_PATH"] = path + (os.pathsep + current if current else "")


def cuda_device_count() -> int:
    """Number of usable CUDA devices, 0 when CUDA is unavailable or broken."""
    register_cuda_libraries()
    try:
        import ctranslate2

        return int(ctranslate2.get_cuda_device_count())
    except Exception as exc:  # noqa: BLE001 - any failure means "no CUDA"
        log.debug("CUDA probe failed: %s", exc)
        return 0


def gpu_load() -> tuple[float, int] | None:
    """``(utilization %, free MiB)`` of the first GPU, or ``None`` when unknown."""
    try:
        result = subprocess.run(
            ["nvidia-smi", "--query-gpu=utilization.gpu,memory.free", "--format=csv,noheader,nounits"],
            capture_output=True,
            text=True,
            timeout=5,
            check=True,
        )
        utilization, free = result.stdout.strip().splitlines()[0].split(",")
        return float(utilization), int(float(free))
    except Exception as exc:  # noqa: BLE001 - nvidia-smi missing or unparsable
        log.debug("GPU load probe failed: %s", exc)
        return None


def usable(min_free_mib: int = 2500) -> bool:
    """Whether a GPU can run a model of the given size at interactive speed.

    A GPU that is already busy (a game, another model) makes inference many
    times slower than a modern CPU, so automatic selection skips it.
    """
    if cuda_device_count() == 0:
        return False
    load = gpu_load()
    if load is None:
        return True
    utilization, free_mib = load
    if utilization > 50 or free_mib < min_free_mib:
        log.info("GPU is busy (%d%% used, %d MiB free); using the CPU instead.", utilization, free_mib)
        return False
    return True


def resolve_device(requested: str) -> str:
    """'auto' -> 'cuda' when a working, idle GPU is present, otherwise 'cpu'."""
    requested = (requested or "auto").lower()
    if requested == "cpu":
        return "cpu"
    if requested == "cuda":
        return "cuda"
    return "cuda" if usable() else "cpu"


def default_compute_type(device: str) -> str:
    return "float16" if device == "cuda" else "int8"
