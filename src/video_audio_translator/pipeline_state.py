"""Durable content identities for completed pipeline artifacts."""

import hashlib
import json
import os
import tempfile
from pathlib import Path


def state_path(media: Path) -> Path:
    media = media.expanduser().resolve()
    return media.parent / f"{media.stem}_generated" / f"{media.stem}.pipeline.json"


def file_digest(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def file_record(path: Path) -> dict:
    path = path.expanduser().resolve()
    return {"path": str(path), "sha256": file_digest(path)}


class PipelineState:
    """Store a record only after a stage has successfully published its outputs."""

    def __init__(self, path: Path):
        self.path = path.expanduser().resolve()
        if self.path.exists():
            try:
                self.data = json.loads(self.path.read_text(encoding="utf-8-sig"))
            except (OSError, ValueError, UnicodeError) as error:
                raise ValueError(f"Cannot read pipeline state {self.path}: {error}") from error
            if (not isinstance(self.data, dict) or self.data.get("schema_version") != 1
                    or not isinstance(self.data.get("artifacts"), dict)):
                raise ValueError(f"Invalid pipeline state: {self.path}")
        else:
            self.data = {"schema_version": 1, "artifacts": {}}

    def matches(self, key: str, inputs: dict[str, Path], outputs: dict[str, Path], settings: dict) -> bool:
        record = self.data["artifacts"].get(key)
        if not isinstance(record, dict) or record.get("settings") != settings:
            return False
        try:
            return (record.get("inputs") == {name: file_record(path) for name, path in inputs.items()}
                    and record.get("outputs") == {name: file_record(path) for name, path in outputs.items()})
        except (OSError, ValueError):
            return False

    def has(self, key: str) -> bool:
        return key in self.data["artifacts"]

    def differences(self, key: str, inputs: dict[str, Path], outputs: dict[str, Path], settings: dict) -> list[str]:
        record = self.data["artifacts"].get(key)
        if not isinstance(record, dict):
            return [f"no completed pipeline record exists for {key}."]
        reasons = []
        saved_settings = record.get("settings")
        if not isinstance(saved_settings, dict):
            reasons.append("the recorded settings are missing or invalid.")
        else:
            for name in sorted(saved_settings.keys() | settings.keys()):
                old, new = saved_settings.get(name), settings.get(name)
                if old != new:
                    if name == "configuration_sha256":
                        reasons.append(f"the stored configuration hash {old} differs from the calculated hash {new}.")
                    else:
                        reasons.append(f"setting {name} differs: stored {old!r}, current {new!r}.")
        for group, paths in (("inputs", inputs), ("outputs", outputs)):
            saved = record.get(group)
            if not isinstance(saved, dict):
                reasons.append(f"the recorded {group} are missing or invalid.")
                continue
            for name, path in paths.items():
                old = saved.get(name)
                if not isinstance(old, dict):
                    reasons.append(f"the recorded {group} entry {name} is missing or invalid.")
                    continue
                try:
                    current = file_record(path)
                except (OSError, ValueError) as error:
                    reasons.append(f"the {name} file {path} cannot be read: {error}.")
                    continue
                if old.get("path") != current["path"]:
                    reasons.append(f"the stored {name} path {old.get('path')} differs from {current['path']}.")
                if old.get("sha256") != current["sha256"]:
                    reasons.append(f"the stored hash of the {name} file {old.get('sha256')} differs from the calculated hash {current['sha256']} ({path}).")
            for name in sorted(saved.keys() - paths.keys()):
                reasons.append(f"the stored {group} entry {name} is no longer expected.")
        return reasons

    def matches_or_adopt(self, key: str, inputs: dict[str, Path], outputs: dict[str, Path], settings: dict, *, adopt: bool = True) -> bool:
        if self.has(key):
            return self.matches(key, inputs, outputs, settings)
        observed = self.data.get("observed_files", [])
        try:
            if not all(file_record(path) in observed for path in (*inputs.values(), *outputs.values())):
                return False
            if adopt:
                self.record(key, inputs, outputs, settings)
            return True
        except (OSError, ValueError):
            return False

    def record(self, key: str, inputs: dict[str, Path], outputs: dict[str, Path], settings: dict) -> None:
        record = {"inputs": {name: file_record(path) for name, path in inputs.items()},
                  "outputs": {name: file_record(path) for name, path in outputs.items()},
                  "settings": settings}
        data = {**self.data, "artifacts": {**self.data["artifacts"], key: record}}
        data["pending_reruns"] = [item for item in data.get("pending_reruns", []) if item != key]
        self._publish(data)

    def remove(self, key: str, *, pending_rerun: bool = False) -> None:
        if key not in self.data["artifacts"]:
            return
        artifacts = dict(self.data["artifacts"])
        del artifacts[key]
        data = {**self.data, "artifacts": artifacts}
        if pending_rerun:
            data["pending_reruns"] = list(dict.fromkeys([*data.get("pending_reruns", []), key]))
        self._publish(data)

    def _publish(self, data: dict) -> None:
        payload = json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=self.path.parent,
                                             prefix=f".{self.path.name}.", suffix=".tmp", delete=False) as stream:
                temporary = Path(stream.name)
                stream.write(payload)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, self.path)
            self.data = data
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)
