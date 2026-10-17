"""Operation-specific dependency setup using the current Python interpreter."""

import importlib
import importlib.util
import os
import shlex
import subprocess
import sys
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path


class DependencyError(RuntimeError):
    """Dependency setup was declined, unavailable, or unsuccessful."""


CPU_PACKAGES = {
    "faster-whisper": ("faster_whisper", "faster-whisper==1.2.1"),
    "ctranslate2": ("ctranslate2", "ctranslate2>=4,<5"),
    "av": ("av", "av>=11"),
    "numpy": ("numpy", "numpy"),
    "onnxruntime": ("onnxruntime", "onnxruntime>=1.14,<2"),
    "tokenizers": ("tokenizers", "tokenizers>=0.13,<1"),
    "huggingface-hub": ("huggingface_hub", "huggingface-hub>=0.21"),
    "tqdm": ("tqdm", "tqdm>=4.23"),
    "PyYAML": ("yaml", "PyYAML>=5.3"),
}
GPU_PACKAGES = [
    "nvidia-cublas-cu12>=12,<13",
    "nvidia-cudnn-cu12>=9,<10",
    "nvidia-cuda-runtime-cu12>=12,<13",
]
TRANSLATION_PACKAGES = {
    "torch": ("torch", "torch>=2.6,<3"),
    "transformers": ("transformers", "transformers>=4.50,<5"),
    "sentencepiece": ("sentencepiece", "sentencepiece>=0.2,<1"),
    "sacremoses": ("sacremoses", "sacremoses>=0.1,<1"),
}


def operation_packages(command: str, synth_backend: str = "kokoro-onnx") -> dict:
    if command in ("mux", "list-audio-tracks"):
        return {"av": ("av", "av>=11")}
    if command == "run":
        return {**CPU_PACKAGES, **TRANSLATION_PACKAGES, **operation_packages("synthesize", synth_backend)}
    if command == "synthesize":
        from .backends.kokoro import SYNTHESIS_BACKENDS

        return SYNTHESIS_BACKENDS[synth_backend].dependencies
    if command == "translate":
        return TRANSLATION_PACKAGES
    if command == "transcribe":
        return CPU_PACKAGES
    return {key: CPU_PACKAGES[key] for key in ("ctranslate2", "numpy", "PyYAML")}


def interactive() -> bool:
    return sys.stdin.isatty() and (sys.stderr.isatty() or sys.stdout.isatty())


def format_command(arguments: list[str]) -> str:
    if os.name == "nt":
        # PowerShell's call operator also handles interpreter paths containing spaces.
        return "& " + " ".join("'" + argument.replace("'", "''") + "'" for argument in arguments)
    return shlex.join(arguments)


def install_packages(requirements: list[str], auto_install: bool | None, *,
                     pip_options: list[str] | None = None, remove_packages: list[str] | None = None) -> None:
    command = [sys.executable, "-m", "pip", "install", *(pip_options or []), *requirements]
    print("\nRequired packages:\n" + "\n".join(f"  - {item}" for item in requirements),
          file=sys.stderr, flush=True)
    print("\nInstallation command:\n  " + format_command(command) + "\n",
          file=sys.stderr, flush=True)
    remove_command = [sys.executable, "-m", "pip", "uninstall", "-y", *(remove_packages or [])]
    if remove_packages:
        print("First replace conflicting ONNX Runtime installations:\n  " + format_command(remove_command) + "\n",
              file=sys.stderr, flush=True)
    permitted = auto_install is True
    if auto_install is None and interactive():
        print("GPU libraries can require large downloads." if any(
            "nvidia-" in item or "torch" in item or "onnxruntime-gpu" in item for item in requirements)
              else "The packages will be installed into the current Python environment.", file=sys.stderr)
        try:
            permitted = input("\nInstall these dependencies now? [y/N] ").strip().lower() in ("y", "yes")
        except EOFError:
            permitted = False
    if not permitted:
        raise DependencyError(
            "Dependencies were not installed. Run the command above, or rerun with "
            "--auto-install true to install them automatically."
        )
    if importlib.util.find_spec("pip") is None:
        bootstrap = format_command([sys.executable, "-m", "ensurepip", "--upgrade"])
        raise DependencyError(f"pip is missing. First run:\n{bootstrap}\nThen run the installation command above.")
    print("\nInstalling dependencies...\n", file=sys.stderr, flush=True)
    if remove_packages:
        removed = subprocess.run(remove_command, check=False)
        if removed.returncode:
            raise DependencyError("Could not remove conflicting runtime packages. Review the pip output above.")
    completed = subprocess.run(command, check=False)
    if completed.returncode:
        raise DependencyError(
            f"Dependency installation failed (exit {completed.returncode}). "
            "Review the pip output and run the installation command above after fixing the cause."
            + (" To restore CPU ONNX Runtime, run:\n" + format_command(
                [sys.executable, "-m", "pip", "install", "onnxruntime>=1.20.1"])
               if remove_packages else "")
        )
    importlib.invalidate_caches()


def missing_packages(packages: dict) -> list[str]:
    missing = []
    for distribution, (module, requirement) in packages.items():
        try:
            installed = version(distribution)
        except PackageNotFoundError:
            installed = None
            if distribution == "onnxruntime":
                try:
                    installed = version("onnxruntime-gpu")
                except PackageNotFoundError:
                    pass
        if installed is None or importlib.util.find_spec(module) is None or (
            distribution == "faster-whisper" and installed != "1.2.1"
        ) or (
            distribution == "kokoro-onnx" and installed != "0.6.1"
        ) or (
            distribution == "transformers" and not (
                installed.split(".")[0] == "4" and int(installed.split(".")[1]) >= 50
            )
        ) or (
            distribution == "torch" and not (
                installed.split(".")[0] == "2" and int(installed.split(".")[1]) >= 6
            )
        ):
            missing.append(requirement)
    return missing


def ensure_dependencies(args) -> None:
    packages = operation_packages(args.command, getattr(args, "resolved_model", {}).get("backend", "kokoro-onnx"))
    missing = missing_packages(packages)
    if missing:
        install_packages(missing, args.auto_install)
        remaining = missing_packages(packages)
        if remaining:
            raise DependencyError("Packages remain unavailable after installation: " + ", ".join(remaining))
    if args.command in ("mux", "list-audio-tracks"):
        return
    if args.command in ("translate", "synthesize"):
        if args.device == "cuda" and not args.list_backend_options:
            from .runtime_setup import ensure_operation_cuda

            ensure_operation_cuda(args)
        return
    needs_gpu = args.command == "check-gpu" or (
        args.device == "cuda" and not args.list_backend_options
    )
    if not needs_gpu:
        return
    from .gpu import GpuLibraryError, prepare_gpu

    indices = args.device_index if args.command == "check-gpu" else 0
    try:
        prepare_gpu(indices)
    except GpuLibraryError as error:
        if os.environ.get("VIDEO_AUDIO_TRANSLATOR_SETUP_RESTARTED") == "1":
            raise DependencyError(
                f"GPU libraries remain unavailable after installation: {error}\n"
                "Check the NVIDIA driver and CUDA library search paths. "
                "Automatic installation will not be repeated."
            ) from error
        print(str(error), file=sys.stderr, flush=True)
        install_packages(GPU_PACKAGES, args.auto_install)
        # A fresh interpreter is needed for native loader search paths on Linux,
        # and avoids stale imported modules after installing native packages.
        restart_with_gpu_libraries(args.invocation)


def restart_with_gpu_libraries(invocation: list[str], setup_key: str | None = None) -> None:
    from importlib.metadata import distribution

    environment = os.environ.copy()
    marker = setup_key or "VIDEO_AUDIO_TRANSLATOR_SETUP_RESTARTED"
    if environment.get(marker) == "1":
        raise DependencyError(
            "GPU libraries are still unavailable after installation. Check the NVIDIA driver "
            "and CUDA library search paths; reinstalling packages again will not help."
        )
    environment[marker] = "1"
    if sys.platform == "linux":
        directories = set()
        for package in ("nvidia-cuda-runtime-cu12", "nvidia-cublas-cu12", "nvidia-cudnn-cu12"):
            try:
                installed = distribution(package)
            except PackageNotFoundError:
                continue
            for entry in installed.files or []:
                if ".so" in str(entry) and "/lib/" in str(entry):
                    directories.add(str(Path(installed.locate_file(entry)).resolve().parent))
        previous = environment.get("LD_LIBRARY_PATH", "")
        environment["LD_LIBRARY_PATH"] = os.pathsep.join(sorted(directories) + ([previous] if previous else []))
    arguments = [sys.executable, "-m", "video_audio_translator", *invocation]
    print("Restarting the requested operation with the installed GPU libraries...", file=sys.stderr, flush=True)
    raise SystemExit(subprocess.run(arguments, env=environment, check=False).returncode)


def pause_on_error(policy: str) -> None:
    if policy == "never" or not interactive():
        return
    try:
        input("\nPress Enter to close...")
    except (EOFError, KeyboardInterrupt):
        pass
