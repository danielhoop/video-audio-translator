"""Shared one-click launcher setup. Uses only the standard library before pip setup."""

import os
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parent
VENV = ROOT / ".venv"


def supported_python():
    return (3, 11) <= sys.version_info[:2] < (3, 14)


def project_requirements():
    import tomllib
    with (ROOT / "pyproject.toml").open("rb") as handle:
        configuration = tomllib.load(handle)
        project = configuration["project"]
    # Device-specific native runtimes remain managed by the CLI's hardware checks.
    extras = [name for name in project.get("optional-dependencies", {}) if name != "gpu"]
    requirements = [*configuration["build-system"]["requires"], "wheel", *project.get("dependencies", [])]
    for name in extras:
        requirements.extend(project["optional-dependencies"][name])
    return extras, requirements


def missing_requirements(requirements):
    from importlib.metadata import PackageNotFoundError, version
    try:
        from packaging.requirements import Requirement
    except ImportError:
        return list(requirements)
    missing = []
    for text in requirements:
        requirement = Requirement(text)
        if requirement.marker and not requirement.marker.evaluate():
            continue
        try:
            installed = version(requirement.name)
        except PackageNotFoundError:
            installed = None
            if requirement.name == "onnxruntime":
                try:
                    installed = version("onnxruntime-gpu")
                except PackageNotFoundError:
                    pass
        if installed is None or installed not in requirement.specifier:
            missing.append(text)
    return missing


def project_is_installed():
    import json
    from importlib.metadata import PackageNotFoundError, distribution
    from urllib.parse import urlparse
    from urllib.request import url2pathname
    try:
        installed = distribution("video-audio-translator")
        direct = json.loads(installed.read_text("direct_url.json") or "{}")
        url = urlparse(direct.get("url", ""))
        path = Path(url2pathname(("//" + url.netloc if url.netloc else "") + url.path)) if url.scheme == "file" else None
        return bool(direct.get("dir_info", {}).get("editable") and path and path.resolve() == ROOT)
    except (PackageNotFoundError, ValueError, OSError):
        return False


def check_tk():
    try:
        import tkinter
        root = tkinter.Tk()
        root.withdraw()
        root.destroy()
    except (ImportError, RuntimeError) as error:
        raise RuntimeError("Python's Tk GUI support is missing. Windows: modify the Python installation and enable Tcl/Tk. "
                           "Linux: install the matching python3-tk package. macOS: use a Python installation with Tk.") from error
    except Exception as error:
        raise RuntimeError(f"Cannot open a desktop window: {error}. Run this launcher in a graphical desktop session. "
                           "If Tk is missing, install Python's Tk support first.") from error


def main(arguments=None):
    arguments = sys.argv[1:] if arguments is None else arguments
    if not supported_python():
        print("This launcher needs Python 3.11, 3.12 or 3.13 (the supported speech-engine versions).", flush=True)
        print("If .venv uses another version, rename that folder and run the launcher again.", flush=True)
        return 1
    try:
        if Path(sys.prefix).resolve() != VENV.resolve():
            executable = VENV / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
            if not executable.is_file():
                print("Preparing a private Python environment in .venv…", flush=True)
                result = subprocess.call([sys.executable, "-m", "venv", str(VENV)], cwd=ROOT)
                if result:
                    print("Could not create the environment. Install Python's venv/ensurepip support and try again.", flush=True)
                    return result
            return subprocess.call([str(executable), str(Path(__file__).resolve()), *arguments], cwd=ROOT)
        check_tk()
        _, requirements = project_requirements()
        missing = missing_requirements(requirements)
        if missing or not project_is_installed():
            print("Installing missing project libraries. First setup can take several minutes and requires Internet access.", flush=True)
            print("Libraries cover transcription, translation, speech synthesis and video-text review.", flush=True)
            if missing:
                print("Missing or incompatible libraries:\n  " + "\n  ".join(missing), flush=True)
            if subprocess.call([sys.executable, "-m", "pip", "--version"], cwd=ROOT, stdout=subprocess.DEVNULL):
                subprocess.check_call([sys.executable, "-m", "ensurepip", "--upgrade"], cwd=ROOT)
            # Resolve transitive dependencies of missing requirements, then register
            # the editable project without repeating dependency resolution.
            if missing:
                subprocess.check_call([sys.executable, "-m", "pip", "install", *missing], cwd=ROOT)
            subprocess.check_call([sys.executable, "-m", "pip", "install", "--no-deps", "--no-build-isolation", "-e", str(ROOT)], cwd=ROOT)
            remaining = missing_requirements(requirements)
            if remaining:
                raise RuntimeError("Some libraries are still missing or incompatible: " + ", ".join(remaining))
        print("Opening Video / Audio Translator…", flush=True)
        return subprocess.call([sys.executable, "-m", "video_audio_translator.gui", *arguments], cwd=ROOT)
    except (OSError, RuntimeError, subprocess.CalledProcessError) as error:
        print(f"\nSetup could not finish: {error}\nFix the issue shown above, then run this launcher again.", flush=True)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
