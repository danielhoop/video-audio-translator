"""Install a pinned native Nemotron runtime without changing Python ML packages."""

from .interaction import read_input

import hashlib
import os
import platform
import shutil
import stat
import sys
import tarfile
import tempfile
import zipfile
from pathlib import Path, PurePosixPath

from .dependencies import DependencyError, format_command, interactive
from .models import download_model


# NVIDIA's published v0.2.0 archive SHA256 values, pinned with the release URLs.
ARCHIVES = {
    ("windows", "x86_64", "cpu"): ("cpu.zip", "82c80451086e86194aba9af19f800da77cd66d1c28d993d0efceffd6cdb49bb8"),
    ("windows", "x86_64", "cuda"): ("cuda.zip", "9ffe5e842c39a7d3211f3b2c3b3aa1bca8c0b2455d96d961ed5f22ec5108f98d"),
    ("linux", "x86_64", "cpu"): ("cpu.tar.gz", "f396057150f1b774935c7414fd32ebc04195a795a34120d78d8c9ecefa1b7507"),
    ("linux", "x86_64", "cuda"): ("cuda.tar.gz", "aef573fcc6c2c759401d2ed03e5ca9e401ed23b0e38cb852d917080c1e2d4515"),
    ("linux", "aarch64", "cpu"): ("cpu.tar.gz", "ac50694d4729f9eae390a9851d38f51269d9af9829b535325539090a3b95c787"),
    ("linux", "aarch64", "cuda"): ("cuda12.tar.gz", "634c622ac77f6fea89ef605c62d684e1f7c45f0c0026be570151481b5ab2379a"),
    ("macos", "x86_64", "cpu"): ("cpu.tar.gz", "d52c318d8197511d4f7eee02bcf05511f7e91b300555a130b562e571695a0f39"),
    ("macos", "aarch64", "cpu"): ("cpu.tar.gz", "6a91355e15d22db6a319144d389d2e1b02f233c1c6808c0da85b6d3283e52296"),
}


def extraction_path(root: Path, name: str) -> Path:
    parts = PurePosixPath(name)
    if (not name or parts.is_absolute() or ".." in parts.parts or "\\" in name or ":" in name):
        raise ValueError(f"Unsafe runtime archive entry: {name!r}")
    target = root.joinpath(*parts.parts)
    if not target.resolve().is_relative_to(root.resolve()):
        raise ValueError("Runtime archive entry escapes the installation directory.")
    return target


def extract_runtime(archive: Path, root: Path) -> None:
    root.mkdir()
    if archive.suffix == ".zip":
        with zipfile.ZipFile(archive) as source:
            for entry in source.infolist():
                target = extraction_path(root, entry.filename)
                if stat.S_ISLNK(entry.external_attr >> 16):
                    raise ValueError("Runtime ZIP symlinks are not supported.")
                if entry.is_dir():
                    target.mkdir(parents=True, exist_ok=True)
                else:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with source.open(entry) as incoming, target.open("wb") as outgoing:
                        shutil.copyfileobj(incoming, outgoing)
    else:
        # Materialize internal library links as regular copies, without creating
        # filesystem symlinks or allowing archive paths outside the staging root.
        links = []
        with tarfile.open(archive, "r:gz") as source:
            for entry in source:
                target = extraction_path(root, entry.name)
                if entry.isdir():
                    target.mkdir(parents=True, exist_ok=True)
                elif entry.isfile():
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with source.extractfile(entry) as incoming, target.open("wb") as outgoing:
                        shutil.copyfileobj(incoming, outgoing)
                    target.chmod(entry.mode & 0o777)
                elif entry.issym() or entry.islnk():
                    origin = ((target.parent / entry.linkname) if entry.issym() else
                              root / entry.linkname).resolve()
                    if not origin.is_relative_to(root.resolve()):
                        raise ValueError("Runtime archive link escapes the installation directory.")
                    links.append((target, origin))
                else:
                    raise ValueError("Unsupported runtime archive entry.")
        while links:
            remaining = []
            for target, origin in links:
                if origin.is_file():
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(origin, target)
                else:
                    remaining.append((target, origin))
            if len(remaining) == len(links):
                raise ValueError("Runtime archive contains unresolved library links.")
            links = remaining


def ensure_runtime(args, model: dict) -> Path:
    if args.diarization_runtime_path is not None:
        executable = args.diarization_runtime_path.expanduser().resolve()
        if not executable.is_file():
            raise ValueError(f"Diarization runtime executable not found: {executable}")
        return executable
    system = {"win32": "windows", "linux": "linux", "darwin": "macos"}.get(sys.platform)
    machine = platform.machine().lower()
    arch = {"amd64": "x86_64", "x86_64": "x86_64", "arm64": "aarch64", "aarch64": "aarch64"}.get(machine)
    artifact = ARCHIVES.get((system, arch, args.diarization_device))
    if artifact is None:
        raise DependencyError("No pinned native diarization archive exists for this platform/device. "
                              "Select --diarization-device cpu, or provide --diarization-runtime-path "
                              "pointing to your own nemo-speech executable.")
    release = model.get("runtime_version", "0.2.0")
    if release != "0.2.0":
        raise DependencyError("Automatic native setup currently supports release 0.2.0. "
                              "Use --diarization-runtime-path for another release.")
    suffix, expected_hash = artifact
    name = f"nemo-speech-{release}-{system}-{arch}-{suffix}"
    identity = f"nemo-speech-{release}-{system}-{arch}-{args.diarization_device}"
    parent = Path(model.get("runtime_directory", "models/runtimes")).expanduser().resolve()
    destination = parent / identity
    binary = "nemo-speech.exe" if system == "windows" else "nemo-speech"
    executable = destination / "bin" / binary
    if executable.is_file():
        return executable
    if destination.exists():
        raise DependencyError(f"Incomplete native installation at {destination}. "
                              "Choose another runtime_directory in the models config or supply "
                              "--diarization-runtime-path to a working installation.")
    url = f"https://github.com/NVIDIA/NeMo-Speech.cpp/releases/download/v{release}/{name}"
    print(f"\nSpeaker detection needs the NVIDIA NeMo-Speech.cpp native runtime.\n\n"
          f"Release: {release}\nDevice: {args.diarization_device}\nDestination: {destination}\n\n"
          f"Download:\n  {url}\n\nThe archive is checked against its pinned SHA-256.\n",
          file=sys.stderr, flush=True)
    permitted = args.auto_install is True
    if args.auto_install is None and interactive():
        try:
            permitted = read_input("\nDownload and install the diarization runtime now? [y/N] ").strip().lower() in ("y", "yes")
        except EOFError:
            permitted = False
    if not permitted:
        command = format_command([sys.executable, "-m", "video_audio_translator",
                                  *args.invocation, "--auto-install", "true"])
        raise DependencyError("Native runtime was not installed. Download/extract the archive above and use "
                              "--diarization-runtime-path, or install automatically with:\n" + command)
    parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=parent, prefix=".nemo-install-") as temporary:
        staging = Path(temporary).resolve()
        if not staging.is_relative_to(parent):
            raise ValueError("Runtime staging directory escaped its configured parent.")
        download_model("diarize", staging, resolved_model={
            "repository": "NVIDIA/NeMo-Speech.cpp", "revision": f"v{release}", "directory": str(staging),
            "files": [{"name": name, "url": url}],
        })
        archive = staging / name
        digest = hashlib.sha256()
        with archive.open("rb") as handle:
            while chunk := handle.read(1024 * 1024):
                digest.update(chunk)
        if digest.hexdigest() != expected_hash:
            raise DependencyError("Native runtime archive failed SHA-256 verification; installation was cancelled.")
        extracted = staging / "extracted"
        extract_runtime(archive, extracted)
        matches = list(extracted.rglob(binary))
        matches = [path for path in matches if path.is_file() and path.parent.name == "bin"]
        if len(matches) != 1:
            raise DependencyError("Runtime archive does not contain a unique bin/nemo-speech executable.")
        root = matches[0].parent.parent
        if not root.resolve().is_relative_to(staging) or not destination.resolve().is_relative_to(parent):
            raise ValueError("Runtime installation paths escaped their configured directories.")
        os.replace(root, destination)
    return executable
