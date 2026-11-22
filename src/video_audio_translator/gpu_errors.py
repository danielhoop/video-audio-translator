"""Keep GPU failure guidance specific to the operation and CLI entry point."""

from .output import OperationCancelled


def gpu_call(args, function, *positional, operation=None, **keywords):
    """Retain the failing GPU operation even when invoked inside another stage."""
    operation = operation or args.command
    device = (getattr(args, "diarization_device", None) if operation == "diarize" else
              "cuda" if operation == "check-gpu" else getattr(args, "device", None))
    try:
        return function(*positional, **keywords)
    except OperationCancelled:
        raise
    except Exception as error:
        if device == "cuda" and not getattr(error, "gpu_not_applicable", False) and not hasattr(error, "gpu_operation"):
            error.gpu_operation = operation
            error.gpu_device = device
        raise


def cpu_fallback_option(args, error) -> str | None:
    if getattr(error, "gpu_not_applicable", False):
        return None
    operation = getattr(error, "gpu_operation", getattr(args, "active_command", args.command))
    device = getattr(error, "gpu_device", getattr(args, "active_device", getattr(args, "device", None)))
    message = str(error).lower()
    if "--diarization-device cpu" in message and getattr(args, "diarization_device", None) == "cuda":
        operation, device = "diarize", "cuda"
    if operation == "diarize":
        device = getattr(error, "gpu_device", getattr(args, "diarization_device", None))
    if operation == "check-gpu":
        device = "cuda"
    gpu_failure = hasattr(error, "gpu_operation") or any(
        token in message for token in ("cuda", "cudnn", "cublas", "gpu", "out of memory", "executionprovider"))
    if device != "cuda" or not gpu_failure:
        return None
    if operation == "diarize":
        return "--diarization-device cpu"
    if operation == "check-gpu":
        return "transcribe --device cpu"
    if operation not in ("transcribe", "translate", "synthesize"):
        return None
    if args.command == "translate-video-text" or getattr(args, "invocation", [])[:1] == ["translate-video-text"]:
        return "--translation-device cpu" if operation == "translate" else None
    if args.command == "run" or getattr(args, "invocation", [])[:1] == ["run"]:
        return {"transcribe": "--device cpu", "translate": "--translation-device cpu",
                "synthesize": "--synthesis-device cpu"}[operation]
    return "--device cpu"


def failure_message(args, error) -> str:
    option = cpu_fallback_option(args, error)
    # Native runtime checks know only the standalone --device flag. Display the
    # orchestrator's actual flag when the same check fails inside run.
    return str(error).replace("--device cpu", option) if option and option.startswith("--") else str(error)


def print_cpu_fallback(args, error) -> None:
    import sys

    option = cpu_fallback_option(args, error)
    if option:
        if args.command == "check-gpu":
            print(f"\nTo transcribe using CPU instead, use: {option}\n"
                  "check-gpu checks CUDA availability only.", file=sys.stderr)
        else:
            print(f"\nTo run the affected operation using CPU instead, rerun with: {option}", file=sys.stderr)
