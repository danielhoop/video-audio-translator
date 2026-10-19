"""Explicit CUDA setup for the PyTorch and ONNX Runtime adapters."""

import os
import json
import subprocess
import sys
from importlib.metadata import PackageNotFoundError, version

from .dependencies import DependencyError, install_packages, restart_with_gpu_libraries
from .gpu import GpuLibraryError, GpuSetupError, prepare_gpu, register_windows_libraries


TORCH_CUDA_INDEX = "https://download.pytorch.org/whl/cu128"
TORCH_CUDA_REQUIREMENT = "torch==2.8.0"
ONNX_CUDA_REQUIREMENT = "onnxruntime-gpu[cuda,cudnn]>=1.21,<1.27"


class RuntimeInstallNeeded(RuntimeError):
    pass


def prepare_torch_cuda() -> dict:
    import torch

    if torch.version.cuda is None:
        raise RuntimeInstallNeeded("The installed PyTorch build supports CPU only. The selected operation needs CUDA-enabled PyTorch.")
    if not torch.cuda.is_available():
        raise GpuSetupError("CUDA-enabled PyTorch is installed but cannot access an NVIDIA GPU. "
                            "Check the NVIDIA driver, or use --device cpu.")
    torch.cuda.init()
    return {"runtime": "pytorch", "version": torch.__version__, "cuda": torch.version.cuda,
            "device_name": torch.cuda.get_device_name(0)}


def prepare_onnx_cuda() -> dict:
    try:
        installed = version("onnxruntime-gpu")
    except PackageNotFoundError:
        raise RuntimeInstallNeeded("GPU synthesis needs onnxruntime-gpu, not the CPU-only onnxruntime package.") from None
    minor = tuple(int(part) for part in installed.split(".")[:2])
    if not (1, 21) <= minor < (1, 27):
        raise RuntimeInstallNeeded("This setup uses the CUDA 12 build of ONNX Runtime (1.21 through 1.26). "
                                   "Newer default GPU wheels use CUDA 13.")
    try:
        version("onnxruntime")
    except PackageNotFoundError:
        pass
    else:
        raise RuntimeInstallNeeded("CPU and GPU ONNX Runtime packages share the same module. "
                                   "Replace them with one GPU runtime installation.")
    register_windows_libraries()
    import onnxruntime as ort

    if "CUDAExecutionProvider" not in ort.get_available_providers():
        raise RuntimeInstallNeeded("The active ONNX Runtime module has no CUDA provider; reinstall the GPU wheel.")
    ort.preload_dlls()
    try:
        prepare_gpu()  # Also checks NVIDIA device access and the shared CUDA 12/cuDNN 9 libraries.
    except GpuLibraryError as error:
        raise RuntimeInstallNeeded(str(error)) from error
    return {"runtime": "onnxruntime-gpu", "version": installed, "provider": "CUDAExecutionProvider"}


def probe_runtime(runtime: str) -> dict:
    """Probe in a child so Windows DLLs are not locked during package replacement."""
    function = "prepare_torch_cuda" if runtime == "pytorch" else "prepare_onnx_cuda"
    script = (
        "import json\nfrom video_audio_translator import runtime_setup as r\n"
        "try:\n"
        f" result={{'ok':True,'info':r.{function}()}}\n"
        "except r.RuntimeInstallNeeded as error:\n"
        " result={'ok':False,'install':True,'message':str(error)}\n"
        "except Exception as error:\n"
        " result={'ok':False,'install':False,'message':str(error)}\n"
        "print('__GPU_PROBE__'+json.dumps(result))\n"
    )
    process = subprocess.run([sys.executable, "-c", script], capture_output=True,
                             text=True, check=False, timeout=60)
    lines = [line for line in process.stdout.splitlines() if line.startswith("__GPU_PROBE__")]
    if not lines or process.returncode:
        raise GpuSetupError(f"GPU runtime check failed: {process.stderr[-2000:] or process.stdout[-2000:]}")
    result = json.loads(lines[-1][len("__GPU_PROBE__"):])
    if result["ok"]:
        return result["info"]
    if result["install"]:
        raise RuntimeInstallNeeded(result["message"])
    raise GpuSetupError(result["message"])


def ensure_operation_cuda(args, *, runtime: str) -> None:
    if sys.platform not in ("win32", "linux"):
        raise GpuSetupError("CUDA execution is supported on Windows/Linux with NVIDIA GPUs. Use --device cpu here.")
    translation = runtime == "pytorch"
    marker = "VIDEO_AUDIO_TRANSLATOR_TORCH_SETUP" if translation else "VIDEO_AUDIO_TRANSLATOR_ONNX_SETUP"
    try:
        print(f"Checking CUDA runtime for {args.command}...", file=sys.stderr, flush=True)
        args.gpu_info = probe_runtime(runtime)
        print(f"CUDA ready for {args.command}: {args.gpu_info}", file=sys.stderr, flush=True)
        return
    except RuntimeInstallNeeded as error:
        if os.environ.get(marker) == "1":
            raise DependencyError(f"GPU setup remains unavailable after installation: {error}. "
                                  "Check the driver/runtime setup, or use --device cpu. Installation will not repeat.") from error
        from .gpu_errors import failure_message, print_cpu_fallback

        print(f"\n{failure_message(args, error)}\n", file=sys.stderr, flush=True)
        print_cpu_fallback(args, error)
    if translation:
        print("The PyTorch backend will use the CUDA 12.8 build from the official PyTorch index.\n",
              file=sys.stderr, flush=True)
        install_packages([TORCH_CUDA_REQUIREMENT], args.auto_install,
                         pip_options=["--upgrade", "--force-reinstall", "--index-url", TORCH_CUDA_INDEX])
    else:
        print("The ONNX backend will use ONNX Runtime's CUDA 12 build and its NVIDIA runtime dependencies.\n",
              file=sys.stderr, flush=True)
        install_packages([ONNX_CUDA_REQUIREMENT], args.auto_install,
                         remove_packages=["onnxruntime", "onnxruntime-gpu"])
    restart_with_gpu_libraries(args.invocation, setup_key=marker)
