"""Operation-specific dependency setup using the current Python interpreter."""

from .interaction import read_input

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
    "ctranslate2": ("ctranslate2", "ctranslate2>=4,<5"),
    "av": ("av", "av>=11"),
    "numpy": ("numpy", "numpy"),
    "PyYAML": ("yaml", "PyYAML>=5.3"),
}
GPU_PACKAGES = [
    "nvidia-cublas-cu12>=12,<13",
    "nvidia-cudnn-cu12>=9,<10",
    "nvidia-cuda-runtime-cu12>=12,<13",
]


def operation_packages(command: str, backend: str | None = None, config_path: Path | None = None) -> dict:
    if command == "review-video-text":
        return {"Pillow": ("PIL", "Pillow>=11,<13")}
    if command == "translate-video-text":
        return {"av": ("av", "av>=11"), "Pillow": ("PIL", "Pillow>=11,<13")}
    if command == "diarize":
        return {key: CPU_PACKAGES[key] for key in ("av", "numpy")}
    if command in ("mux", "list-audio-tracks"):
        return {"av": ("av", "av>=11")}
    if command == "run":
        return {**operation_packages("transcribe", config_path=config_path),
                **operation_packages("translate", config_path=config_path),
                **operation_packages("synthesize", config_path=config_path)}
    if command in ("transcribe", "translate", "synthesize", "ocr"):
        from .backend_registry import backend_definition, backend_dependencies

        return backend_dependencies(backend_definition(command, backend, config_path))
    return {key: CPU_PACKAGES[key] for key in ("ctranslate2", "numpy", "PyYAML")}


def interactive() -> bool:
    from .interaction import gui_input_enabled
    return gui_input_enabled() or (sys.stdin.isatty() and (sys.stderr.isatty() or sys.stdout.isatty()))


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
            permitted = read_input("\nInstall these dependencies now? [y/N] ").strip().lower() in ("y", "yes")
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
    try:
        from packaging.requirements import Requirement
    except ImportError:
        return ["packaging>=23", *(requirement for module, requirement in packages.values())]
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
        if (installed is None or importlib.util.find_spec(module) is None
                or installed not in Requirement(requirement).specifier):
            missing.append(requirement)
    return missing


def ensure_dependencies(args) -> None:
    selected = getattr(args, "resolved_model", {}).get("backend") or getattr(args, "backend", None)
    packages = operation_packages(args.command, selected, getattr(args, "config_path", None))
    if args.command == "mux" and getattr(args, "white_noise", 0):
        packages = {**packages, "numpy": CPU_PACKAGES["numpy"]}
    if args.command == "mux" and getattr(args, "with_text", None) is not None:
        packages = {**packages, **operation_packages("translate-video-text", config_path=getattr(args, "config_path", None))}
    if args.command == "transcribe" and getattr(args, "multilingual_source", False) and not args.list_backend_options:
        packages = {**packages, "lingua-language-detector": ("lingua", "lingua-language-detector==2.1.1")}
    missing = missing_packages(packages)
    if missing:
        install_packages(missing, args.auto_install)
        remaining = missing_packages(packages)
        if remaining:
            raise DependencyError("Packages remain unavailable after installation: " + ", ".join(remaining))
    # Visual OCR, translation and rendering prepare their own runtimes with
    # their respective device settings; the visual namespace has no --device.
    if args.command in ("mux", "list-audio-tracks", "translate-video-text"):
        return
    if args.command == "diarize":
        from .diarization import prepare_diarization

        prepare_diarization(args)
        return
    if args.command == "transcribe" and getattr(args, "diarize", False) and not args.list_backend_options:
        from .diarization import prepare_diarization

        prepare_diarization(args)
    if args.command in ("transcribe", "translate", "synthesize"):
        from .backend_registry import backend_definition

        runtime = backend_definition(args.command, selected, args.config_path).get("runtime", "adapter")
        if runtime in ("pytorch", "onnxruntime") and args.device == "cuda" and not args.list_backend_options:
            from .runtime_setup import ensure_operation_cuda

            from .gpu_errors import gpu_call

            gpu_call(args, ensure_operation_cuda, args, runtime=runtime)
        if runtime != "ctranslate2":
            if runtime == "none" and args.device == "cuda" and not args.list_backend_options:
                raise DependencyError("The selected backend does not support GPU execution; use --device cpu.")
            return
    needs_gpu = args.command == "check-gpu" or (
        args.device == "cuda" and not args.list_backend_options
    )
    if not needs_gpu:
        return
    from .gpu_errors import gpu_call

    indices = args.device_index if args.command == "check-gpu" else 0
    gpu_call(args, _ensure_ctranslate_cuda, args, indices)


def _ensure_ctranslate_cuda(args, indices) -> None:
    from .gpu import GpuLibraryError, prepare_gpu

    try:
        prepare_gpu(indices)
    except GpuLibraryError as error:
        if os.environ.get("VIDEO_AUDIO_TRANSLATOR_SETUP_RESTARTED") == "1":
            raise DependencyError(
                f"GPU libraries remain unavailable after installation: {error}\n"
                "Check the NVIDIA driver and CUDA library search paths. "
                "Automatic installation will not be repeated."
            ) from error
        from .gpu_errors import failure_message, print_cpu_fallback

        print(failure_message(args, error), file=sys.stderr, flush=True)
        print_cpu_fallback(args, error)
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
    if environment.get('VIDEO_AUDIO_TRANSLATOR_STAGE_REQUEST'):
        arguments = [sys.executable, '-m', 'video_audio_translator.stage_worker',
                     environment['VIDEO_AUDIO_TRANSLATOR_STAGE_REQUEST'],
                     environment['VIDEO_AUDIO_TRANSLATOR_STAGE_RESULT']]
    print("Restarting the requested operation with the installed GPU libraries...", file=sys.stderr, flush=True)
    raise SystemExit(subprocess.run(arguments, env=environment, check=False).returncode)


def pause_on_error(policy: str) -> None:
    from .interaction import gui_input_enabled
    if policy == "never" or gui_input_enabled() or not interactive():
        return
    try:
        read_input("\nPress Enter to close...")
    except (EOFError, KeyboardInterrupt):
        pass
