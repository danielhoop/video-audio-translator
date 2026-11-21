"""Durable transcription and translation journals."""

import json
import math
import os
import sys
import tempfile
import time
from pathlib import Path

from .output import json_safe


CHECKPOINT_INTERVAL_SECONDS = 60.0


def file_identity(path: Path) -> dict:
    stat = path.stat()
    return {"path": str(path.resolve()), "size": stat.st_size, "mtime_ns": stat.st_mtime_ns}


def validate_segment(segment: dict, previous: dict | None, index: int) -> None:
    if not isinstance(segment, dict) or segment.get("id") != f"segment-{index + 1:06d}":
        raise ValueError("Invalid checkpoint segment ID.")
    if not isinstance(segment.get("text"), str) or not isinstance(segment.get("words"), list):
        raise ValueError("Invalid checkpoint segment text or words.")
    for item in [segment, *segment["words"]]:
        if not isinstance(item, dict):
            raise ValueError("Invalid checkpoint word.")
        start, end = item.get("start"), item.get("end")
        if (any(type(value) not in (int, float) or not math.isfinite(value) for value in (start, end))
                or start < 0 or end < start):
            raise ValueError("Checkpoint timestamps must be finite, nonnegative and ordered.")
    if previous is not None and segment["start"] < previous["start"]:
        raise ValueError("Checkpoint segments must be chronological.")


class _CheckpointJournal:
    def _start_buffering(self) -> None:
        self._write_buffer = []
        self._last_flush = time.monotonic()

    def _create(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        header = {"type": "header", "checkpoint_version": 1, "signature": self.signature}
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(mode="wb", dir=self.path.parent,
                                             prefix=f".{self.path.name}.", suffix=".tmp", delete=False) as handle:
                temporary = Path(handle.name)
                data = self._encode(header)
                handle.write(data)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, self.path)
            self._valid_bytes = len(data)
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)

    @staticmethod
    def _encode(record: dict) -> bytes:
        return (json.dumps(json_safe(record), ensure_ascii=False, allow_nan=False,
                           separators=(",", ":")) + "\n").encode("utf-8")

    def _append(self, record: dict) -> None:
        self._write_buffer.append(record)
        self.flush()

    def flush(self, *, force: bool = False) -> None:
        if not self._write_buffer:
            return
        if not force and time.monotonic() - self._last_flush < CHECKPOINT_INTERVAL_SECONDS:
            return
        data = b"".join(self._encode(record) for record in self._write_buffer)
        with self.path.open("r+b") as handle:
            handle.seek(self._valid_bytes)
            handle.truncate()  # Remove only a torn, uncommitted final record.
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        # Clear first: if Ctrl+C arrives before advancing the byte counter, the
        # error handler must not append those already-written records twice.
        self._write_buffer = []
        self._valid_bytes += len(data)
        self._last_flush = time.monotonic()

    def preserve_pending(self) -> None:
        """Save completed work on graceful interruption without masking its cause."""
        try:
            self.flush(force=True)
        except Exception as error:
            from .stage_warnings import warn
            warn('CHECKPOINT_SAVE_FAILED', f"Could not save the latest pending checkpoint records: {error}")

    def finish(self) -> None:
        self.flush(force=True)


class TranscriptionCheckpoint(_CheckpointJournal):
    def __init__(self, path: Path, signature: dict, *, resume: bool):
        self.path = path
        self.signature = json.loads(json.dumps(json_safe(signature), allow_nan=False))
        self.segments = []
        self.info = {}
        self._valid_bytes = 0
        self._pending = []
        self._pending_info = {}
        self._replacing = False
        self.keep = 0
        self.start_seconds = 0.0
        if resume and path.exists():
            try:
                self._load()
            except (ValueError, KeyError, TypeError, UnicodeError) as error:
                raise ValueError(f"Cannot resume transcription checkpoint {path}: {error}\n"
                                 "Use --no-resume to start a new checkpoint, or choose another output path.") from error
        else:
            self._create()
        self._previous_end = max((segment["end"] for segment in self.segments), default=0.0)
        if self.segments:
            threshold = max(0.0, self._previous_end - 30.0)
            prefix_end = 0.0
            candidates = []
            for index, segment in enumerate(self.segments):
                if segment["start"] <= threshold and prefix_end <= segment["start"]:
                    candidates.append((index, segment["start"], segment["start"] - prefix_end))
                prefix_end = max(prefix_end, segment["end"],
                                 *(word["end"] for word in segment["words"]))
            if candidates:
                latest = candidates[-1]
                pauses = [item for item in candidates if item[2] >= 0.2 and latest[1] - item[1] <= 10]
                self.keep, start, _ = pauses[-1] if pauses else latest
                # Align the cut to a decoded sample without crossing retained speech.
                self.start_seconds = math.ceil(start * 16000) / 16000
            self._replacing = True
        self._start_buffering()

    @property
    def retained_segments(self) -> list[dict]:
        return self.segments[:self.keep]

    @property
    def context_text(self) -> str:
        return " ".join(segment["text"] for segment in self.retained_segments)

    def _load(self) -> None:
        with self.path.open("rb") as handle:
            first = handle.readline()
            if not first.endswith(b"\n"):
                raise ValueError("Incomplete checkpoint header.")
            header = json.loads(first)
            if header.get("type") != "header" or header.get("checkpoint_version") != 1:
                raise ValueError("Unknown checkpoint format.")
            if header.get("signature") != self.signature:
                raise ValueError("The input, audio track, model, runtime or transcription settings have changed.")
            self._valid_bytes = handle.tell()
            for line in handle:
                if not line.endswith(b"\n"):
                    print("Ignoring an incomplete final checkpoint record.", file=sys.stderr)
                    break
                record = json.loads(line)
                if record.get("type") != "segments" or not isinstance(record.get("segments"), list):
                    raise ValueError("Invalid checkpoint record.")
                keep = record.get("replace_from", len(self.segments))
                if type(keep) is not int or not 0 <= keep <= len(self.segments):
                    raise ValueError("Invalid checkpoint replacement boundary.")
                previous = self.segments[keep - 1] if keep else None
                for index, segment in enumerate(record["segments"], keep):
                    validate_segment(segment, previous, index)
                    previous = segment
                info = record.get("info")
                if not isinstance(info, dict) or not isinstance(info.get("language"), str):
                    raise ValueError("Invalid checkpoint transcription metadata.")
                del self.segments[keep:]
                self.segments.extend(record["segments"])
                self.info = info
                self._valid_bytes += len(line)

    def set_info(self, info: dict) -> None:
        self._pending_info = info

    def add_segment(self, segment: dict) -> None:
        try:
            self._add_segment(segment)
        except ValueError:
            print(f"Transcription segment diagnostic (resume offset: {self.start_seconds!r} seconds):",
                  file=sys.stderr, flush=True)
            print(repr(segment), file=sys.stderr, flush=True)
            raise

    def _add_segment(self, segment: dict) -> None:
        if self._replacing:
            previous = self._pending[-1] if self._pending else (self.segments[self.keep - 1] if self.keep else None)
            validate_segment(segment, previous, self.keep + len(self._pending))
            self._pending.append(segment)
            # Preserve the old saved tail until replacement catches up. Repeated
            # interruptions during the overlap must not move the checkpoint back.
            if segment["end"] >= self._previous_end:
                self._commit_replacement()
        else:
            validate_segment(segment, self.segments[-1] if self.segments else None, len(self.segments))
            self._append({"type": "segments", "segments": [segment], "info": self._pending_info})
            self.segments.append(segment)
            self.info = self._pending_info

    def _commit_replacement(self) -> None:
        self._append({"type": "segments", "replace_from": self.keep,
                      "segments": self._pending, "info": self._pending_info})
        del self.segments[self.keep:]
        self.segments.extend(self._pending)
        self._pending = []
        self.info = self._pending_info
        self._replacing = False

    def finish(self) -> None:
        # A successful pass may correct hallucinations and finish earlier than
        # the former tail. Only EOF authorizes that shorter replacement.
        if self._replacing:
            self._commit_replacement()
        super().finish()


class TranslationCheckpoint(_CheckpointJournal):
    def __init__(self, path: Path, signature: dict, units: list[dict], *, resume: bool):
        self.path = path
        self.signature = json.loads(json.dumps(json_safe(signature), allow_nan=False))
        self.units = units
        self.segments = []
        self._valid_bytes = 0
        if resume and path.exists():
            try:
                self._load()
            except (ValueError, KeyError, TypeError, UnicodeError) as error:
                raise ValueError(f"Cannot resume translation checkpoint {path}: {error}\n"
                                 "Use --no-resume to start a new checkpoint, or choose another output path.") from error
        else:
            self._create()
        self._start_buffering()

    def _validate_batch(self, segments: list[dict]) -> None:
        offset = len(self.segments)
        if not segments or offset + len(segments) > len(self.units):
            raise ValueError("Invalid translation checkpoint batch size.")
        if len(segments) != min(self.signature["batch_size"], len(self.units) - offset):
            raise ValueError("Checkpoint contains an incomplete translation batch.")
        for index, segment in enumerate(segments, offset):
            if not isinstance(segment, dict) or segment.get("id") != f"translation-{index + 1:06d}":
                raise ValueError("Invalid translation checkpoint unit ID.")
            if not isinstance(segment.get("text"), str) or not segment["text"].strip():
                raise ValueError("Checkpoint contains an empty or invalid translation.")
            if segment.get("words") != []:
                raise ValueError("Translated words must not inherit source word timestamps.")
            if any(segment.get(key) != value for key, value in self.units[index].items()):
                raise ValueError("Checkpoint source units or timings do not match the transcript.")

    def _load(self) -> None:
        with self.path.open("rb") as handle:
            first = handle.readline()
            if not first.endswith(b"\n"):
                raise ValueError("Incomplete checkpoint header.")
            header = json.loads(first)
            if (not isinstance(header, dict) or header.get("type") != "header"
                    or header.get("checkpoint_version") != 1):
                raise ValueError("Unknown checkpoint format.")
            # Device is execution metadata, not a translation compatibility
            # constraint. Ignore it in both signatures so existing journals can
            # also resume after switching between CPU and CUDA.
            saved_signature = header.get("signature")
            if not isinstance(saved_signature, dict) or (
                {key: value for key, value in saved_signature.items() if key != "device"}
                != {key: value for key, value in self.signature.items() if key != "device"}
            ):
                raise ValueError("The input, source units, model, language pair, runtime or translation settings have changed.")
            self._valid_bytes = handle.tell()
            for line in handle:
                if not line.endswith(b"\n"):
                    print("Ignoring an incomplete final translation checkpoint record.", file=sys.stderr)
                    break
                record = json.loads(line)
                if (not isinstance(record, dict) or record.get("type") != "batch"
                        or type(record.get("offset")) is not int or record["offset"] != len(self.segments)
                        or not isinstance(record.get("segments"), list)):
                    raise ValueError("Invalid translation checkpoint batch record.")
                self._validate_batch(record["segments"])
                self.segments.extend(record["segments"])
                self._valid_bytes += len(line)

    def add_batch(self, segments: list[dict]) -> None:
        self._validate_batch(segments)
        self._append({"type": "batch", "offset": len(self.segments), "segments": segments})
        self.segments.extend(segments)
