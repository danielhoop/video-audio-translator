"""Ordered background assessment and atomic persistence of immutable review snapshots."""

import hashlib
import queue
import threading
from concurrent.futures import ThreadPoolExecutor


class ReviewSaveQueue:
    def __init__(self, session, assessor=None, config_path=None, auto_install=False, translation_threads=1):
        self.path, self.backup_path = session.path, session.backup_path
        self.fingerprint = session.fingerprint
        self.store = getattr(session, "store", None)
        self.assessor = assessor
        from .visual_review_translation import ReviewTranslations
        self.translations = ReviewTranslations(config_path, auto_install, translation_threads)
        from .visual_manual import ManualOCR
        self.manual_ocr = ManualOCR(config_path, review_directory=session.review_directory,
                                    original_frames=session.original_frames)
        from .visual_review_serialization import ReviewTimestampCache
        self.timestamp_cache = ReviewTimestampCache()
        from .visual_frame_text import FrameTextLengthCache
        self.frame_text_cache = FrameTextLengthCache()
        self.events = queue.Queue()
        self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="visual-review-save")
        self.lock = threading.Lock()
        self.pending = 0
        self.error = None
        self.sequence = 0
        self.activity = ("idle", "Saved")
        self.unsaved = []

    def set_activity(self, kind, message):
        self.activity = (kind, message)

    def submit(self, snapshot, *, retry=False, action=None):
        with self.lock:
            if retry:
                if self.pending:
                    raise ValueError("Wait for pending saves before retrying.")
                self.error = None
            self.pending += 1
            self.sequence += 1
            sequence = self.sequence
        try:
            self.executor.submit(self._save, sequence, snapshot, action, retry=retry)
        except BaseException:
            with self.lock:
                self.pending -= 1
            raise
        return sequence

    def move_history(self, *, redo=False):
        # Tk drains pending saves before calling this. Keep navigation on the
        # same worker, with its result installed before another edit can start.
        with self.lock:
            if self.pending or self.error:
                raise ValueError("Finish saving review edits before using Undo or Redo.")
            future = self.executor.submit(self.store.move_history, redo=redo)
        return future.result()

    def _save(self, sequence, document, action=None, *, retry=False):
        jobs = [(sequence, document, action)]
        if retry and self.store is not None:
            jobs = [*self.unsaved, *jobs]
            self.unsaved.clear()
        try:
            for index, job in enumerate(jobs):
                if self.error is None:
                    self._save_snapshot(*job)
                if self.error is not None:
                    if self.store is not None:
                        self.unsaved.extend(jobs[index:])
                    break
        finally:
            with self.lock:
                self.pending -= 1
                if not self.pending:
                    self.activity = ("idle", "Saved" if self.error is None else "Save failed — edits retained")

    def _save_snapshot(self, sequence, document, action):
        temporary = None
        try:
            document = self.manual_ocr.apply(document, lambda message: self.set_activity("ocr", message))
            document, translation_errors = self.translations.apply(
                document, lambda message: self.set_activity("translation", message))
            from .visual_review_settings import apply_ocr_threshold, review_thresholds
            if document.get("processing", {}).get("visual_review", {}).get("thresholds"):
                document = apply_ocr_threshold(document, review_thresholds(document))
            if self.assessor is not None:
                self.set_activity("dictionary", "Loading dictionaries and checking source/translation coverage…")
                document = self.assessor.assess_document(document)
            self.set_activity("saving", "Updating frame text lengths and saving JSON…")
            document = self.frame_text_cache.update(document)
            if self.store is not None:
                self.set_activity("saving", "Saving review edits…")
                self.store.save(document, action=action)
                self.events.put(("saved", sequence, document))
                for error in translation_errors:
                    self.events.put(("translation-error", sequence, error))
                return
            from .video_translation import parse_json_bytes, save_json, stage_json
            from .synthesis import publish
            raw = self.path.read_bytes() if self.path.exists() else None
            if (hashlib.sha256(raw).hexdigest() if raw is not None else None) != self.fingerprint:
                raise ValueError("The JSON changed outside this window. External changes were preserved; save your pending review to another file or reopen it.")
            if raw is not None and not self.backup_path.exists():
                self.set_activity("saving", "Creating the temporary review backup…")
                save_json(self.backup_path, parse_json_bytes(raw), False)
            self.set_activity("saving", "Saving the review JSON…")
            temporary = stage_json(self.path, document, timestamp_cache=self.timestamp_cache)
            fingerprint = hashlib.sha256(temporary.read_bytes()).hexdigest()
            current = self.path.read_bytes() if self.path.exists() else None
            if (hashlib.sha256(current).hexdigest() if current is not None else None) != self.fingerprint:
                raise ValueError("The JSON changed outside this window. External changes were preserved.")
            publish(temporary, self.path, self.fingerprint is not None)
            self.fingerprint = fingerprint
            self.events.put(("saved", sequence, document))
            for error in translation_errors:
                self.events.put(("translation-error", sequence, error))
        except BaseException as error:
            self.error = error if isinstance(error, Exception) else RuntimeError(str(error))
            self.events.put(("error", sequence, self.error))
        finally:
            try:
                if temporary is not None:
                    temporary.unlink(missing_ok=True)
            except OSError as error:
                self.error = error
                self.events.put(("error", sequence, error))

    def shutdown(self, wait=True):
        self.executor.shutdown(wait=wait)
        if not wait and self.pending:
            return
        for backend in self.translations.backends.values():
            torch = getattr(backend, "torch", None)
            if torch is not None and getattr(backend, "device", None) == "cuda":
                try:
                    torch.cuda.empty_cache()
                except Exception:
                    pass
        self.translations.backends.clear()
        self.manual_ocr.engines.clear()
