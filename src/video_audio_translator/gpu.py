"""CUDA runtime discovery and diagnostics, without loading model weights."""

import ctypes
import os
import sys
from importlib.metadata import PackageNotFoundError, distribution
from pathlib import Path


class GpuSetupError(RuntimeError):
    """An actionable GPU configuration failure."""


class GpuLibraryError(GpuSetupError):
    """CUDA runtime libraries are missing or cannot be loaded; pip may help."""


def gpu_library_message(error: object) -> str:
    return (
        "The GPU libraries (CUDA 12/cuDNN 9) could not be loaded.\n\n"
        f"Technical details:\n  {error}\n\n"
        'Manual installation:\n  python -m pip install -e ".[gpu]"\n\n'
        "Library discovery (after manual installation):\n"
        "  Windows: installed NVIDIA pip packages are discovered automatically.\n"
        "           For a manual installation, add their bin directories to PATH.\n"
        "  Linux: add the NVIDIA library directories to LD_LIBRARY_PATH before starting Python.\n"
        "  Hint: Installing through the prompt below also configures library discovery automatically."
    )


# DLL directory registrations and loaded libraries must survive for the process.
_dll_directories: dict[Path, object] = {}
_libraries: dict[str, object] = {}


def register_windows_libraries() -> list[Path]:
    """Expose NVIDIA pip-package DLLs to Python and native LoadLibrary calls."""
    if sys.platform != "win32":
        return []
    directories = []
    for package in ("nvidia-cuda-runtime-cu12", "nvidia-cublas-cu12", "nvidia-cudnn-cu12"):
        try:
            installed = distribution(package)
        except PackageNotFoundError:
            continue
        for entry in installed.files or []:
            if str(entry).lower().endswith(".dll"):
                parent = Path(installed.locate_file(entry)).resolve().parent
                if parent.is_dir() and parent not in directories:
                    directories.append(parent)
    for directory in directories:
        if directory not in _dll_directories:
            _dll_directories[directory] = os.add_dll_directory(str(directory))
    # CTranslate2/cuDNN also load libraries through native APIs that search PATH.
    existing = os.environ.get("PATH", "").split(os.pathsep)
    additions = [str(directory) for directory in directories if str(directory) not in existing]
    if additions:
        os.environ["PATH"] = os.pathsep.join(additions + existing)
    return directories


def prepare_gpu(device_indices: int | list[int] = 0) -> dict:
    if sys.platform not in ("win32", "linux"):
        raise GpuSetupError("This backend supports CUDA on Windows/Linux only. Use --device cpu on this platform.")
    directories = register_windows_libraries()
    import ctranslate2

    indices = device_indices if isinstance(device_indices, list) else [device_indices]
    if not indices or any(type(index) is not int or index < 0 for index in indices):
        raise GpuSetupError("GPU device indices must be nonnegative integers.")
    try:
        count = ctranslate2.get_cuda_device_count()
        if not count:
            raise GpuSetupError(
                "No CUDA GPU is available. Check your NVIDIA driver, or use --device cpu."
            )
        for index in indices:
            if index >= count:
                raise GpuSetupError(f"GPU index {index} is unavailable; detected {count} CUDA device(s).")
        supported = [set(ctranslate2.get_supported_compute_types("cuda", index)) for index in indices]
    except (RuntimeError, ValueError) as error:
        raise GpuSetupError(f"CUDA device initialization failed: {error}") from error

    names = (
        ("cublasLt64_12.dll", "cublas64_12.dll", "cudnn64_9.dll")
        if sys.platform == "win32" else
        ("libcublasLt.so.12", "libcublas.so.12", "libcudnn.so.9")
    )
    try:
        for name in names:
            if name not in _libraries:
                _libraries[name] = (
                    ctypes.WinDLL(name) if sys.platform == "win32"
                    else ctypes.CDLL(name, mode=ctypes.RTLD_GLOBAL)
                )
        cudnn = _libraries[names[-1]]
        cudnn.cudnnGetVersion.restype = ctypes.c_size_t
        cudnn_version = int(cudnn.cudnnGetVersion())
    except (OSError, AttributeError) as error:
        raise GpuLibraryError(gpu_library_message(error)) from error
    return {
        "device_count": count, "device_indices": indices,
        "compute_types": sorted(set.intersection(*supported)),
        "cudnn_version": cudnn_version,
        "library_directories": [str(path) for path in directories],
    }
