"""Local visual-text review with ordered background translation and persistence."""

import copy
import hashlib
import json
from bisect import bisect_left
from datetime import datetime, timezone
from pathlib import Path

from .visual_review_widgets import bind_table_boundaries


INFORMATIONAL_REASONS = {"moving-text", "complex-background", "low-contrast", "rotated-text"}
REVIEW_OK_BACKGROUND = "#90ee90"
COPY_SOURCE_BACKGROUND = "#ffd966"


def needs_review(track):
    return bool(track.get("enabled", True) and not track.get("reviewed", False) and
                (set(track.get("review_reasons", [])) - INFORMATIONAL_REASONS or track.get("unclear")))


def reference_preview(text):
    return text[:100] + "..." if len(text) > 200 or text.count("\n") > 2 else text


def frame_references(track):
    """Every saved frame that observed a track, including its initial frame."""
    references = {}
    initial = track.get("review_frame", {})
    for image, timestamp in [(track.get("review_image"), track["start"]),
                             (initial.get("image"), initial.get("timestamp", track["start"]))] + [
            (item.get("sample_image"), item.get("timestamp", track["start"]))
            for item in track.get("observations", [])]:
        if image:
            name = str(image).replace("\\", "/").rsplit("/", 1)[-1]
            references[name] = {"image": image, "timestamp": timestamp}
    return references


def frame_index(document):
    frames = {}
    for track in document["tracks"]:
        for name, reference in frame_references(track).items():
            entry = frames.setdefault(name, dict(reference, name=name, track_ids=[]))
            entry["track_ids"].append(track["id"])
    return sorted(frames.values(), key=lambda item: (item["timestamp"], item["name"]))


class ReviewSession:
    def __init__(self, path, review_directory=None):
        from .video_translation import validate_visual

        self.path = Path(path).expanduser().resolve()
        raw = self.path.read_bytes()
        def reject_constant(value):
            raise ValueError(f"Nonfinite JSON number: {value}")
        self.document = json.loads(raw.decode("utf-8-sig"),parse_constant=reject_constant)
        validate_visual(self.document)
        self.fingerprint = hashlib.sha256(raw).hexdigest()
        self.backup_path = self.path.with_name(self.path.stem + ".review-backup.json")
        self.undo_stack = []
        self.save_queue = None
        recorded = self.document.get("processing", {}).get("review_directory")
        candidates = [Path(recorded)] if recorded else []
        if recorded:
            candidates.append(self.path.parent / recorded.replace("\\", "/").rsplit("/",1)[-1])
        candidates.append(self.path.with_suffix(".review"))
        self.review_directory = (Path(review_directory).expanduser().resolve() if review_directory else
                                 next((p for p in candidates if p.is_dir()), candidates[0]))
        self._sample_times = None

    def track(self, identifier):
        return next(t for t in self.document["tracks"] if t["id"] == identifier)

    def languages(self):
        return list(dict.fromkeys(v for v in (self.document.get("source_language"),
                                             self.document.get("secondary_source_language")) if v))

    def _commit(self):
        if self.save_queue is not None:
            self.save_queue.submit(self.document)
            return
        from .video_translation import save_json, stage_json
        from .synthesis import publish

        raw = self.path.read_bytes()
        if hashlib.sha256(raw).hexdigest() != self.fingerprint:
            raise ValueError("The JSON changed outside this window. Reopen it before saving; your external changes were preserved.")
        if not self.backup_path.exists():
            save_json(self.backup_path, json.loads(raw), False)
        temporary = stage_json(self.path,self.document)
        try:
            fingerprint = hashlib.sha256(temporary.read_bytes()).hexdigest()
            if hashlib.sha256(self.path.read_bytes()).hexdigest() != self.fingerprint:
                raise ValueError("The JSON changed outside this window. Reopen it before saving; your external changes were preserved.")
            publish(temporary,self.path,True)
            self.fingerprint = fingerprint
        finally:
            temporary.unlink(missing_ok=True)

    def _begin_edit(self, identifiers=()):
        """Queued snapshots stay immutable; copy only tracks touched by this edit."""
        if self.save_queue is not None:
            identifiers = set(identifiers)
            self.document = dict(self.document, tracks=[copy.deepcopy(t) if t["id"] in identifiers else t
                                                       for t in self.document["tracks"]])
            if identifiers:
                self.document.pop("frame_text_lengths", None)

    def enable_background_saves(self, assessor=None, config_path=None, auto_install=False):
        from .visual_review_save import ReviewSaveQueue
        self.save_queue = ReviewSaveQueue(self, assessor, config_path, auto_install)

    def merge_dictionary_results(self, saved):
        """Merge evidence without reverting edits queued after this snapshot."""
        evidence = {t["id"]: t for t in saved["tracks"]}
        updated = []
        for current in self.document["tracks"]:
            previous = evidence.get(current["id"])
            track = current
            if previous is not None:
                request = current.get("_translation_request")
                if (request and request == previous.get("last_review_translation_request")
                        and current["text"] == previous["text"]
                        and current.get("language") == previous.get("language")):
                    track = dict(current)
                    for key in ("translated_text", "translation_status", "translation_outdated",
                                "review_translation_error", "last_review_translation_request"):
                        if key in previous:
                            track[key] = previous[key]
                        else:
                            track.pop(key, None)
                    track.pop("_translation_request", None)
                    track["review_history"] = [*current.get("review_history", []), *[
                        record for record in previous.get("review_history", [])
                        if record.get("request") == request]]
                    current = track
                for text_key, metric, language in (("text", "dictionary_review", current.get("language", self.document["source_language"])),
                                                   ("translated_text", "translation_dictionary_review", self.document.get("target_language"))):
                    value = previous.get(metric)
                    if (value and current.get(text_key) == value.get("text") and language == value.get("language")):
                        if track is current:
                            track = dict(current)
                        track[metric] = value
                # Only use snapshot flags when the same decision and texts still apply.
                if all(current.get(key) == previous.get(key) for key in
                       ("text", "translated_text", "language", "reviewed", "enabled", "review_status")):
                    if track is current:
                        track = dict(current)
                    track["review_reasons"] = previous["review_reasons"]
            updated.append(track)
        self.document = dict(self.document, tracks=updated)
        from .visual_frame_text import frame_text_signature
        if "frame_text_lengths" in saved and frame_text_signature(self.document) == frame_text_signature(saved):
            self.document["frame_text_lengths"] = saved["frame_text_lengths"]
        else:
            self.document.pop("frame_text_lengths", None)
        if "dictionary_review" in saved.get("processing", {}):
            self.document["processing"] = dict(self.document.get("processing", {}),
                                               dictionary_review=saved["processing"]["dictionary_review"])

    def decide(self, identifier, action, text=None, field="text", language=None, auto_translate=False):
        self.decide_many([identifier], action, field, {identifier: (text, language)}, auto_translate)

    def _request_translation(self, track):
        import uuid
        target = self.document.get("target_language")
        language = track.get("language", self.document["source_language"])
        if not target:
            raise ValueError("This JSON has no target language.")
        if language == target:
            track.update(translated_text=track["text"], translation_status="already-target-language")
            track.pop("translation_outdated", None)
            track.pop("_translation_request", None)
        else:
            if self.save_queue is None:
                raise ValueError("Translation requires the background save queue.")
            track["_translation_request"] = uuid.uuid4().hex
            track["translation_status"] = "needs-translation"
            if track.get("translated_text"):
                track["translation_outdated"] = True
        track.pop("review_translation_error", None)

    def request_translation(self, identifier, source, language):
        if not source.strip() or language not in self.languages():
            raise ValueError("Enter nonempty source text and choose a declared source language.")
        previous = copy.deepcopy(self.track(identifier))
        self._begin_edit([identifier])
        track = self.track(identifier)
        try:
            track.update(text=source.strip(), language=language)
            track.pop("dictionary_review", None)
            self._request_translation(track)
            self._commit()
        except BaseException:
            track.clear()
            track.update(previous)
            raise
        self.undo_stack.append([(identifier, previous)])

    def save_review_thresholds(self, values):
        from .visual_review_settings import validate_thresholds, apply_ocr_threshold, review_thresholds
        values = {**review_thresholds(self.document), **validate_thresholds(values)}
        original = self.document
        self.document = dict(original, processing=copy.deepcopy(original.get("processing", {})))
        self.document["processing"].setdefault("visual_review", {})["thresholds"] = values
        self.document = apply_ocr_threshold(self.document, values)
        try:
            self._commit()
        except BaseException:
            self.document = original
            raise

    def save_retranslation(self,identifier,source_text,language,translated_text,provenance,expected=None):
        track = self.track(identifier)
        def stable(value):
            result = {key: item for key, item in value.items()
                      if key not in ("dictionary_review", "translation_dictionary_review")}
            result["review_reasons"] = [reason for reason in result.get("review_reasons", [])
                                        if reason not in ("low-dictionary-coverage", "low-translation-dictionary-coverage")]
            return result
        if expected is not None and stable(track) != stable(expected):
            raise ValueError("This item changed while translating. Translate it again using its current text.")
        if not source_text.strip() or not translated_text.strip() or language not in self.languages():
            raise ValueError("Translation requires nonempty source/target text and a declared source language.")
        previous = copy.deepcopy(track)
        self._begin_edit([identifier])
        track = self.track(identifier)
        try:
            track.update(text=source_text.strip(),language=language,translated_text=translated_text.strip(),translation_status="translated")
            track.pop("translation_outdated", None)
            track.setdefault("review_history",[]).append({"action":"retranslate","time":datetime.now(timezone.utc).isoformat(),
                "previous_text":previous["text"],"previous_translation":previous.get("translated_text"),
                "text":track["text"],"translated_text":track["translated_text"],"settings":provenance})
            self._commit()
        except BaseException:
            track.clear()
            track.update(previous)
            raise
        self.undo_stack.append([(identifier,previous)])

    def transfer_threshold(self, metric="text"):
        import math
        key = "frame_rectangle_threshold_percent" if metric == "rectangles" else "frame_transfer_threshold_percent"
        value = self.document.get("processing", {}).get("visual_review", {}).get(key, 3.0)
        return value if type(value) in (int,float) and math.isfinite(value) and 0 <= value <= 100 else 3.0

    def save_transfer_threshold(self, value, metric="text", count_threshold=20.0):
        import math
        if not math.isfinite(value) or not 0 <= value <= 100:
            raise ValueError("Similarity threshold must be from 0 to 100 percent.")
        if metric == "rectangles" and (not math.isfinite(count_threshold) or not 0 <= count_threshold <= 100):
            raise ValueError("Rectangle count threshold must be from 0 to 100 percent.")
        previous = copy.deepcopy(self.document.get("processing", {}))
        self._begin_edit()
        self.document["processing"] = copy.deepcopy(previous)
        settings = self.document.setdefault("processing", {}).setdefault("visual_review", {})
        key = "frame_rectangle_threshold_percent" if metric == "rectangles" else "frame_transfer_threshold_percent"
        settings[key] = value
        if metric == "rectangles":
            settings["frame_rectangle_count_threshold_percent"] = count_threshold
        try:
            self._commit()
        except BaseException:
            self.document["processing"] = previous
            raise

    def save_transfer_search(self, values, matching=None):
        from .visual_transfer import validate_similarity_settings,validate_region_matching
        values = validate_similarity_settings(values)
        if matching is not None:
            matching = validate_region_matching(matching)
        previous = copy.deepcopy(self.document.get("processing", {}))
        self._begin_edit()
        self.document["processing"] = copy.deepcopy(previous)
        settings = self.document.setdefault("processing", {}).setdefault("visual_review", {})
        settings.update(frame_similarity=values,
                        frame_transfer_threshold_percent=values["text_percent"],
                        frame_rectangle_threshold_percent=values["position_percent"],
                        frame_rectangle_count_threshold_percent=values["count_percent"])
        if matching is not None:
            settings["frame_region_matching"] = matching
        try:
            self._commit()
        except BaseException:
            self.document["processing"] = previous
            raise

    def transfer_frames(self, sources, frames, mode, allow_ambiguous=False, matching=None):
        working, previous = self.prepare_frame_transfer(self.document, sources, frames, mode, allow_ambiguous, matching)
        return self.commit_frame_transfer(working, previous)

    @staticmethod
    def prepare_frame_transfer(original, sources, frames, mode, allow_ambiguous=False, matching=None):
        """Build and validate a detached transaction without touching GUI/session state."""
        from .visual_transfer import apply_transfer
        from .video_translation import validate_visual
        working = dict(original, tracks=copy.deepcopy(original["tracks"]))
        working.pop("frame_text_lengths", None)
        previous = {}
        for frame in frames:
            changes, _ = apply_transfer(working, sources, frame, mode, allow_ambiguous, matching)
            for identifier, saved in changes:
                if identifier not in previous:
                    previous[identifier] = saved
        if previous:
            validate_visual(working)
        return working, previous

    def commit_frame_transfer(self, working, previous):
        if not previous:
            return 0
        original = self.document
        self.document = working
        try:
            self._commit()
        except BaseException:
            self.document = original
            raise
        self.undo_stack.append(list(previous.items()))
        return len(previous)

    def decide_editors(self, identifier, action, source, translation, language, auto_translate=False,
                       translation_edited=None):
        """Save both editor values in one publication and one undo entry."""
        previous = copy.deepcopy(self.track(identifier))
        source_changed = (source.strip() != previous["text"] or
                          language != previous.get("language", self.document["source_language"]))
        target_changed = (translation.strip() != previous.get("translated_text", "")
                          if translation_edited is None else translation_edited)
        if not target_changed:
            translation = previous.get("translated_text", "")
        translated = self.document.get("stage") == "translated"
        if action == "accepted" and translated and target_changed and not translation.strip():
            raise ValueError("Enter nonempty translation text before accepting.")
        self._begin_edit([identifier])
        try:
            self._apply_decision(identifier, action, source, "text", language)
            if action == "accepted" and translated:
                if translation.strip() and (target_changed or not source_changed):
                    self._apply_decision(identifier, action, translation, "translated_text")
                    track = self.track(identifier)
                    track["translation_status"] = "reviewed"
                    track.pop("translation_outdated", None)
                elif auto_translate:
                    self._request_translation(self.track(identifier))
            self._commit()
        except BaseException:
            track = self.track(identifier)
            track.clear()
            track.update(previous)
            raise
        self.undo_stack.append([(identifier, previous)])

    def decide_many(self, identifiers, action, field="text", edits=None, auto_translate=False):
        identifiers = list(dict.fromkeys(identifiers))
        if not identifiers:
            return
        previous = [(identifier, copy.deepcopy(self.track(identifier))) for identifier in identifiers]
        self._begin_edit(identifiers)
        try:
            for identifier in identifiers:
                track = self.track(identifier)
                text, language = (edits or {}).get(identifier, (track.get(field), None))
                self._apply_decision(identifier, action, text, field, language)
                if auto_translate and action == "accepted" and field == "text":
                    self._request_translation(self.track(identifier))
            self._commit()
        except BaseException:
            for identifier, saved in previous:
                track = self.track(identifier)
                track.clear()
                track.update(saved)
            raise
        self.undo_stack.append(previous)

    def _apply_decision(self, identifier, action, text=None, field="text", language=None):
        if action not in ("accepted", "rejected") or field not in ("text", "translated_text"):
            raise ValueError("Invalid review action or text field.")
        track = self.track(identifier)
        previous = copy.deepcopy(track)
        if action == "accepted":
            if not isinstance(text, str) or not text.strip():
                raise ValueError("Enter nonempty text before accepting.")
            text = text.strip()
            if field == "text" and language is not None and language not in self.languages():
                raise ValueError("Choose the primary or secondary source language.")
        try:
            track.pop("_translation_request", None)
            if action == "accepted":
                changed = text != track.get(field)
                track[field] = text
                if field == "text":
                    language_changed = language is not None and language != track.get("language", self.document["source_language"])
                    if language is not None:
                        track["language"] = language
                    if changed or language_changed:
                        if track.get("translated_text"):
                            track["translation_outdated"] = True
                        track["translation_status"] = "needs-translation"
                        track.pop("dictionary_review", None)
                elif changed or track.get("translation_outdated"):
                    track["translation_status"] = "reviewed"
                    track.pop("translation_outdated", None)
                    track.pop("translation_dictionary_review", None)
            track["enabled"] = action != "rejected"
            track["reviewed"] = True
            track["review_status"] = action
            track["review_reasons"] = []
            track.pop("unclear", None)
            track.setdefault("review_history", []).append({
                "action": action, "field": field, "time": datetime.now(timezone.utc).isoformat(),
                "previous_text": previous.get(field), "text": track.get(field),
                "previous_language": previous.get("language", self.document["source_language"]),
                "language": track.get("language", self.document["source_language"]),
                "resolved_reasons": previous.get("review_reasons", []),
                "previous_enabled": previous.get("enabled", True),
            })
        except BaseException:
            track.clear()
            track.update(previous)
            raise

    def undo(self):
        if not self.undo_stack:
            return None
        previous = self.undo_stack[-1]
        original = self.document
        current = copy.deepcopy(self.document["tracks"]) if self.save_queue is None else None
        self._begin_edit(identifier for identifier, _ in previous)
        for identifier, saved in previous:
            if saved is None:
                self.document["tracks"] = [track for track in self.document["tracks"] if track["id"] != identifier]
            else:
                track = self.track(identifier)
                track.clear()
                track.update(saved)
        try:
            self._commit()
        except BaseException:
            if self.save_queue is None:
                self.document["tracks"] = current
            else:
                self.document = original
            raise
        self.undo_stack.pop()
        return previous[0][0]

    def image_paths(self, track):
        def resolve(value, fallback):
            if value:
                path = Path(value)
                for candidate in (self.review_directory/str(value).replace("\\", "/").rsplit("/",1)[-1], path, self.path.parent/path):
                    if candidate.is_file():
                        return candidate
            return fallback if fallback.is_file() else None

        crop = resolve(track.get("review_crop"), self.review_directory/f"{track['id']}.png")
        context = resolve(track.get("review_image"), self.review_directory/"missing-context")
        if context is None and crop is not None:
            # Older documents lack explicit image references. The crop is saved
            # just before its annotated frame, so use the first subsequent image.
            if self._sample_times is None:
                samples = sorted((p.stat().st_mtime_ns, str(p)) for p in self.review_directory.glob("sample-*.jpg"))
                self._sample_times = samples
            index = bisect_left(self._sample_times, (crop.stat().st_mtime_ns, ""))
            if index < len(self._sample_times):
                context = Path(self._sample_times[index][1])
        return crop, context


class ReviewWindow:
    def __init__(self, root, path=None, review_directory=None, field=None, config_path=None, auto_install=False,
                 dictionary_check=False, async_saves=False, async_loading=False):
        import tkinter as tk
        from tkinter import ttk

        self.root, self.session, self.identifier = root, None, None
        self._review_backup_paths = set()
        self._frame_browser = None
        self.config_path,self.auto_install = config_path,auto_install is True
        from .backend_registry import read_config
        self.review_config = read_config(config_path)
        self.dictionary_check = dictionary_check
        self.async_saves = async_saves or dictionary_check
        self._dictionary_auto_install = auto_install
        self._save_poll = None
        self._opening_check = False
        self.async_loading = async_loading
        self._loading_document = False
        self._load_poll = None
        self._load_generation = 0
        self._spinning = False
        self._after_saves = None
        self._save_message = ""
        self._sessions = []
        self._translation_busy,self._translation_job = False,None
        self.review_directory, self.initial_field = review_directory, field
        self._loading = False
        self._images = []
        self.sort_column, self.sort_reverse = "#0", False
        self._tooltip = None
        root.title("Video text review")
        root.geometry(f"{min(1560, max(960, root.winfo_screenwidth()-80))}x850")
        root.minsize(960, 680)
        root.columnconfigure(0, weight=1)
        root.rowconfigure(1, weight=1)
        header = ttk.Frame(root, padding=10)
        header.grid(row=0, column=0, sticky="ew")
        ttk.Button(header, text="Open visual JSON…", command=self.open_file).pack(side="left")
        ttk.Button(header, text="Review frames…", command=self.open_frames).pack(side="left", padx=6)
        self.path_label = ttk.Label(header, text="Open a completed OCR or translated visual JSON")
        self.path_label.pack(side="left", padx=12)
        self.save_status = tk.StringVar(value="Saved")
        self.save_label = ttk.Label(header, textvariable=self.save_status)
        self.save_label.pack(side="right", padx=8)
        self.spinner = ttk.Progressbar(header, mode="indeterminate", length=45)
        self.retry_save_button = ttk.Button(header, text="Retry save", command=self.retry_save)
        self.save_copy_button = ttk.Button(header, text="Save copy…", command=self.save_copy)
        self.settings_button = ttk.Button(header, text="⚙", width=3, command=self.open_thresholds)
        self.settings_button.pack(side="right", padx=4)
        from .visual_transfer_ui import tooltip
        tooltip(self.settings_button, "Review thresholds for this JSON")
        info = ttk.Button(header, text="ⓘ", width=3, command=self.translation_help)
        info.pack(side="right")
        info.bind("<Enter>", lambda event: self.show_tooltip(info))
        info.bind("<Leave>", lambda event: self.hide_tooltip())
        info.bind("<FocusIn>", lambda event: self.show_tooltip(info))
        info.bind("<FocusOut>", lambda event: self.hide_tooltip())
        body = ttk.Panedwindow(root, orient="horizontal")
        body.grid(row=1, column=0, sticky="nsew", padx=10)
        left, right = ttk.Frame(body, padding=5), ttk.Frame(body, padding=10)
        body.add(left, weight=3)
        body.add(right, weight=3)
        left.columnconfigure(0, weight=1)
        left.rowconfigure(2, weight=1)
        self.filter_var = tk.StringVar(value="Needs review")
        filters = ttk.Combobox(left, textvariable=self.filter_var, state="readonly",
                              values=["Needs review", "Low OCR score", "Low source coverage", "Low translation coverage",
                                      "Low coverage in either", "Not reviewed", "All", "Accepted", "Rejected"])
        filters.grid(row=0, column=0, sticky="ew", pady=(0, 6))
        self.filter_box = filters
        filters.bind("<<ComboboxSelected>>", lambda event: self.refresh_list())
        self.search = tk.StringVar()
        self.search_match_case = tk.BooleanVar(value=False)
        self.search_whole_word = tk.BooleanVar(value=False)
        self.search_regex = tk.BooleanVar(value=False)
        self._changing_search_options = False
        search_controls = ttk.Frame(left)
        search_controls.grid(row=1, column=0, sticky="ew", pady=(0, 6))
        search_controls.columnconfigure(0, weight=1)
        ttk.Label(search_controls, text="Search Track / Proposed text").grid(row=0, column=0, sticky="w")
        search_line = ttk.Frame(search_controls)
        search_line.grid(row=1,column=0,sticky="ew",pady=(0,6))
        search_line.columnconfigure(0,weight=1)
        entry = ttk.Entry(search_line, textvariable=self.search)
        entry.grid(row=0,column=0,sticky="ew")
        for column,label,variable in ((1,"Match case",self.search_match_case),
                                      (2,"Whole word",self.search_whole_word),(3,"Regex",self.search_regex)):
            ttk.Checkbutton(search_line,text=label,variable=variable).grid(row=0,column=column,padx=(6,0))
            variable.trace_add("write",lambda *args,key=label:self.search_options_changed(key))
        confidence_controls = ttk.Frame(search_controls)
        confidence_controls.grid(row=2, column=0, sticky="ew")
        ttk.Label(confidence_controls, text="OCR confidence:").pack(side="left")
        self.confidence_mode = tk.StringVar(value="At least")
        confidence_mode = ttk.Combobox(confidence_controls, textvariable=self.confidence_mode,
                                      values=["Below", "At least"], state="readonly", width=8)
        confidence_mode.pack(side="left", padx=4)
        self.confidence_threshold = tk.StringVar(value="0")
        ttk.Spinbox(confidence_controls, from_=0, to=100, increment=1, width=6,
                    textvariable=self.confidence_threshold).pack(side="left")
        ttk.Label(confidence_controls, text="% (table filter only)").pack(side="left", padx=4)
        self.item_count = ttk.Label(confidence_controls, text="0 items", anchor="e")
        self.item_count.pack(side="right", padx=(8, 0))
        self.confidence_mode.trace_add("write", lambda *args: self.refresh_list())
        self.confidence_threshold.trace_add("write", lambda *args: self.refresh_list())
        self.search.trace_add("write", lambda *args: self.refresh_list())
        self.tree = ttk.Treeview(left, columns=("frame", "text", "characters", "confidence", "source_dict", "target_dict", "included", "short"), show="tree headings", selectmode="extended")
        bind_table_boundaries(self.tree, lambda row: setattr(self, "_range_anchor", row),
                              lambda: getattr(self, "_range_anchor", None))
        for column, title in self.table_headings():
            self.tree.heading(column, text=title, command=lambda c=column: self.sort_by(c))
        self.tree.column("#0", width=100, stretch=False)
        self.tree.column("frame", width=130, stretch=False)
        self.tree.column("text", width=190)
        self.tree.column("characters", width=55, stretch=False, anchor="e")
        self.tree.column("confidence", width=65, stretch=False)
        for column in ("source_dict", "target_dict"):
            self.tree.column(column, width=100, stretch=False, anchor="e")
        for column in ("included", "short"):
            self.tree.column(column, width=55, stretch=False, anchor="center")
        self.tree.tag_configure("needs-review", foreground="#000000")
        self.tree.tag_configure("okay", foreground="#000000", background=REVIEW_OK_BACKGROUND)
        self.tree.grid(row=2, column=0, sticky="nsew")
        scroll = ttk.Scrollbar(left, orient="vertical", command=self.tree.yview)
        scroll.grid(row=2, column=1, sticky="ns")
        self.tree.configure(yscrollcommand=scroll.set)
        horizontal = ttk.Scrollbar(left, orient="horizontal", command=self.tree.xview)
        horizontal.grid(row=3, column=0, sticky="ew")
        self.tree.configure(xscrollcommand=horizontal.set)
        self.tree.bind("<<TreeviewSelect>>", self.select)
        self.tree.bind("<Double-Button-1>", self.open_text_frame)
        self.tree.bind("<Button-1>", self._set_range_anchor, add="+")
        self.tree.bind("<Up>", self._reset_range_anchor, add="+")
        self.tree.bind("<Down>", self._reset_range_anchor, add="+")
        self.tree.bind("<Shift-Up>", lambda event: self.extend_selection(-1))
        self.tree.bind("<Shift-Down>", lambda event: self.extend_selection(1))
        self.tree.bind("<Delete>", self.exclude_selected)
        self.tree.bind("<Control-a>", self.select_all)
        self.tree.bind("<Control-A>", self.select_all)
        self.tree.bind("<Command-a>", self.select_all)
        self.tree.bind("<Button-3>", self.context_menu)
        self.tree.bind("<Control-Button-1>", self.mac_context_menu)
        self.menu = tk.Menu(self.tree, tearoff=False)
        self.menu.add_command(label="Accept all selected", command=lambda: self.bulk_decide("accepted"))
        self.menu.add_command(label="Reject all selected", command=lambda: self.bulk_decide("rejected"))
        self.menu.add_separator()
        self.menu.add_command(label="Show all in this frame", command=lambda:self.frame_action("show"))
        self.menu.add_command(label="Reject all text in this frame", command=lambda:self.frame_action("reject"))
        self.menu.add_command(label="Frame -> similar frame(s)", command=lambda:self.frame_action("transfer"))
        self.menu.add_command(label="Text -> similar text(s)", command=self.open_similar_texts)
        right.columnconfigure(0, weight=1)
        right.rowconfigure(2, weight=2)
        right.rowconfigure(4, weight=3)
        right.rowconfigure(7, weight=1)
        self.metadata = ttk.Label(right, text="Choose a track", wraplength=620)
        self.metadata.grid(row=0, column=0, sticky="ew", pady=(0, 5))
        ttk.Label(right, text="Detected region (enlarged for reading)").grid(row=1, column=0, sticky="w")
        from .visual_review_preview import ImagePreview
        self.crop_label = ImagePreview(right, width=600, height=170, text="No crop")
        self.crop_label.grid(row=2, column=0, sticky="nsew", pady=5)
        self.crop_label.bind("<Double-Button-1>", lambda event: self.open_image("crop"))
        self.context_caption = ttk.Label(right,text="Context frame")
        self.context_caption.grid(row=3,column=0,sticky="w")
        self.context_label = ImagePreview(right, width=600, height=300, text="No context image")
        self.context_label.grid(row=4, column=0, sticky="nsew", pady=5)
        self.context_label.bind("<Double-Button-1>", lambda event: self.open_image("context"))
        self.original = ttk.Frame(right)
        self.original.grid(row=5, column=0, sticky="ew", pady=5)
        from tkinter import font as tkfont
        self.reference_font = tkfont.nametofont("TkDefaultFont").copy()
        self.reference_font.configure(weight="bold", underline=True)
        self.references = {}
        for row, title in enumerate(("Original OCR", "Translated", "Source text")):
            frame = ttk.Frame(self.original)
            frame.grid(row=row, column=0, sticky="ew")
            link = ttk.Label(frame, text=title, font=self.reference_font, cursor="hand2", takefocus=True)
            link.pack(side="left", anchor="n", padx=(0, 8))
            if title == "Translated":
                self.retranslate_button = ttk.Button(frame,text="Translate again",width=15,command=self.retranslate)
                self.retranslate_button.pack(side="right",padx=(6,0))
            value = ttk.Label(frame, wraplength=480)
            value.pack(side="left", fill="x", expand=True)
            link.bind("<Button-1>", lambda event, t=title: self.show_reference(t))
            link.bind("<Return>", lambda event, t=title: self.show_reference(t))
            self.references[title] = (frame, value)
        self.coverage_labels = {}
        for row, key, title in ((3, "dictionary_review", "Source dictionary"),
                                (4, "translation_dictionary_review", "Translation dictionary")):
            label = ttk.Label(self.original, wraplength=600, cursor="hand2")
            label.grid(row=row, column=0, sticky="ew", pady=2)
            label.bind("<Button-1>", lambda event, k=key, t=title: self.show_coverage(k, t))
            self.coverage_labels[key] = (label, title)
        controls = ttk.Frame(right)
        controls.grid(row=6, column=0, sticky="ew", pady=5)
        self.field_hint = ttk.Label(right, text="", wraplength=620)
        self.field_hint.grid(row=9, column=0, sticky="w")
        ttk.Label(controls, text="Source language:").pack(side="left", padx=(12, 5))
        self.language_var = tk.StringVar()
        self.language_box = ttk.Combobox(controls, textvariable=self.language_var, width=10, state="readonly")
        self.language_box.pack(side="left")
        self.included_var = tk.BooleanVar(value=False)
        editors = ttk.Frame(right)
        editors.grid(row=7, column=0, sticky="nsew", pady=5)
        editors.columnconfigure(0, weight=1, uniform="text_editors")
        editors.columnconfigure(1, weight=1, uniform="text_editors")
        editors.rowconfigure(1, weight=1)
        self.source_title = ttk.Label(editors, text="Source text")
        self.source_title.grid(row=0, column=0, sticky="w")
        self.editor = tk.Text(editors, height=3, width=30, wrap="word", undo=True)
        self.editor.grid(row=1, column=0, sticky="nsew", padx=(0, 6), pady=(2, 0))
        self.translation_title = ttk.Label(editors, text="Translation")
        self.translation_title.grid(row=0, column=1, sticky="w", padx=(6, 0))
        self.translation_editor = tk.Text(editors, height=3, width=30, wrap="word", undo=True)
        self.translation_editor.grid(row=1, column=1, sticky="nsew", padx=(6, 0), pady=(2, 0))
        buttons = ttk.Frame(right)
        buttons.grid(row=8, column=0, sticky="ew", pady=8)
        self.accept_button = ttk.Button(buttons, text="Accept / save edits", command=self.accept)
        self.accept_button.pack(side="left")
        self.included_box = ttk.Checkbutton(buttons, text="Included", variable=self.included_var,
                                          command=self.toggle_inclusion, state="disabled")
        self.included_box.pack(side="left", padx=8)
        ttk.Button(buttons, text="Undo last save", command=self.undo).pack(side="left")
        self.discard_button = ttk.Button(buttons, text="Discard edits", command=self.show_current)
        self.discard_button.pack(side="left", padx=6)
        ttk.Button(buttons, text="Next", command=lambda: self.navigate(1)).pack(side="right", padx=5)
        ttk.Button(buttons, text="Previous", command=lambda: self.navigate(-1)).pack(side="right")
        self.status = tk.StringVar(value="Each decision is saved immediately. A temporary backup is kept until this window closes.")
        ttk.Label(root, textvariable=self.status, padding=10, wraplength=1150).grid(row=2, column=0, sticky="ew")
        self.activity_text = tk.StringVar()
        self.activity_font = tkfont.nametofont("TkDefaultFont").copy()
        self.activity_font.configure(weight="bold")
        self.activity_label = ttk.Label(root, textvariable=self.activity_text, font=self.activity_font,
                                        foreground="#000000", background="#ffff00",
                                        padding=(10, 0, 10, 8), wraplength=1150)
        self.activity_label.grid(row=3, column=0, sticky="ew")
        self.activity_label.grid_remove()
        root.bind("<Control-Return>", lambda event: self.accept())
        root.bind("<Control-Delete>", lambda event: self.reject())
        self.editor.bind("<<Modified>>", self.editor_changed)
        self.translation_editor.bind("<<Modified>>", self.editor_changed)
        root.protocol("WM_DELETE_WINDOW", self.close)
        root.bind("<Destroy>",self.translation_destroyed,add="+")
        if path is not None:
            self.load(path)
        if self.async_saves:
            self._save_poll = root.after(50, self.poll_saves)

    @staticmethod
    def table_headings():
        return (("#0", "Track"), ("frame", "Frame"), ("text", "Proposed text"),
                ("characters", "Chars"), ("confidence", "OCR"),
                ("source_dict", "Source dict."), ("target_dict", "Translation dict."),
                ("included", "Incl."), ("short", "Short"))

    def short_status(self, track):
        from .visual_text import text_character_count
        minimum = self.session.document.get("processing", {}).get("ocr_min_length")
        if type(minimum) is not int or minimum < 0:
            minimum = self.review_config.get("defaults", {}).get("translate-video-text", {}).get("ocr-min-length", 3)
        if type(minimum) is not int or minimum < 0:
            minimum = 3
        count = text_character_count(track["text"])
        return count < minimum, count, minimum

    def toggle_inclusion(self):
        from tkinter import messagebox
        if not self.session or not self.identifier:
            return
        identifier = self.identifier
        track = self.session.track(identifier)
        included = bool(self.included_var.get())
        dirty = self.dirty()
        try:
            needs_translation = included and self.async_saves and self.session.document.get("stage") == "translated" and (
                not track.get("translated_text") or track.get("translation_outdated"))
            self.session.decide(identifier, "accepted" if included else "rejected", track["text"], "text",
                                track.get("language", self.session.document["source_language"]),
                                auto_translate=needs_translation)
        except Exception as error:
            self.included_var.set(track.get("enabled", True))
            messagebox.showerror("Could not change inclusion", str(error), parent=self.root)
            return
        if dirty:
            self.refresh_coverage_cells()
        else:
            self.refresh_list(preferred=identifier, force=True)
        self.status.set(f"{'Included' if included else 'Excluded'} {identifier}; the change is queued for saving." if self.session.save_queue else
                        f"{'Included' if included else 'Excluded'} {identifier}; saved.")

    def exclude_selected(self, event=None):
        """Exclude selected stored texts without discarding editor drafts."""
        from tkinter import messagebox
        if event is not None and event.state & 0x0004:
            return  # Preserve the window's existing Control+Delete shortcut.
        if not self.session or not self.tree.selection():
            return "break"
        identifiers = list(self.tree.selection())
        dirty = self.dirty()
        try:
            self.session.decide_many(identifiers, "rejected", "text")
        except Exception as error:
            messagebox.showerror("Could not change inclusion", str(error), parent=self.root)
            return "break"
        if dirty:
            self.refresh_coverage_cells()
        else:
            self.refresh_list(preferred=self.identifier, force=True)
        result = "queued for saving" if self.session.save_queue else "saved"
        self.status.set(f"Excluded {len(identifiers)} selected texts; {result}.")
        return "break"

    def current_thresholds(self):
        from .visual_review_settings import review_thresholds
        return review_thresholds(self.session.document if self.session else {}, self.review_config)

    def open_thresholds(self):
        if self.session and not self._opening_check:
            from .visual_review_settings_ui import ThresholdDialog
            self.threshold_dialog = ThresholdDialog(self)

    @staticmethod
    def low_coverage(evidence):
        return bool(evidence and evidence.get("status") == "assessed" and
                    evidence["coverage_percent"] < evidence["minimum_coverage_percent"])

    @staticmethod
    def track_tag(track):
        return ("okay" if track.get("enabled", True) and not needs_review(track)
                and not track.get("translation_outdated") and not track.get("_translation_request")
                and not track.get("review_translation_error") else "needs-review")

    @classmethod
    def coverage_cell(cls, track, key):
        evidence = track.get(key) or {}
        value = evidence.get("coverage_percent")
        return (f"{value:.1f}%" + (" !" if cls.low_coverage(evidence) else "")) if value is not None else "—"

    def show_coverage(self, key, title):
        if self.session and self.identifier:
            evidence = self.session.track(self.identifier).get(key)
            self.text_dialog(title, json.dumps(evidence, ensure_ascii=False, indent=2) if evidence else "Not assessed")

    def retry_save(self):
        if self.session and self.session.save_queue and not self.session.save_queue.pending:
            self.session.save_queue.submit(self.session.document, retry=True)
            self._save_message = ""
            self.retry_save_button.pack_forget()
            self.save_copy_button.pack_forget()

    def save_copy(self):
        from tkinter import filedialog, messagebox
        session = self.session
        if not session or not session.save_queue or session.save_queue.pending:
            return
        path = filedialog.asksaveasfilename(parent=self.root, title="Save pending review to a new JSON",
                                           defaultextension=".json", filetypes=[("Visual JSON", "*.json")])
        if not path:
            return
        path = Path(path).expanduser().resolve()
        if path.suffix.lower() != ".json":
            messagebox.showerror("Choose a JSON filename", "The review copy must use a .json filename.", parent=self.root)
            return
        if path.exists():
            messagebox.showerror("Choose a new file", "Choose a filename that does not exist, to preserve existing files.", parent=self.root)
            return
        assessor = session.save_queue.assessor
        session.save_queue.shutdown(wait=False)
        session.path, session.fingerprint = path, None
        session.backup_path = path.with_name(path.stem + ".review-backup.json")
        session.enable_background_saves(assessor, self.config_path, self.auto_install)
        self._review_backup_paths.add(session.backup_path)
        self.path_label.configure(text=str(path))
        self._save_message = ""
        self.retry_save_button.pack_forget()
        self.save_copy_button.pack_forget()
        session._commit()

    def poll_saves(self):
        import queue
        from tkinter import messagebox
        self._save_poll = None
        session = self.session
        saver = session.save_queue if session else None
        refresh = False
        if saver:
            while True:
                try:
                    kind, sequence, result = saver.events.get_nowait()
                except queue.Empty:
                    break
                if kind == "saved":
                    session.fingerprint = saver.fingerprint
                    session.merge_dictionary_results(result)
                    refresh = True
                    self._opening_check = False
                elif kind == "translation-error":
                    self.status.set(result)
                    messagebox.showerror("Translation failed; source saved", result, parent=self.root)
                else:
                    self._opening_check = False
                    self._after_saves = None
                    refresh = True
                    self._save_message = f"Save failed; edits remain in memory: {result}"
                    self.status.set(self._save_message)
                    self.retry_save_button.pack(side="right", padx=4)
                    self.save_copy_button.pack(side="right", padx=4)
                    messagebox.showerror("Could not save review", self._save_message, parent=self.root)
            if refresh:
                self._translation_busy = any(track.get("_translation_request") for track in session.document["tracks"])
                self.sync_translation_editor()
                if self.dirty():
                    self.refresh_coverage_cells()
                else:
                    self.refresh_list(preferred=self.identifier, force=True)
                self.update_references()
            message = ("Save failed — edits retained" if saver.error else
                       "Translating / Saving…" if saver.pending and self._translation_busy else
                       "Checking dictionaries / Saving…" if saver.pending else "Saved")
            self.save_status.set(message)
            if not saver.pending and not saver.error and self._after_saves:
                callback, self._after_saves = self._after_saves, None
                callback()
                if getattr(self, "_closed", False):
                    return
        self.update_activity()
        self._save_poll = self.root.after(50, self.poll_saves)

    def update_activity(self):
        saver = self.session.save_queue if self.session else None
        kind, detail = saver.activity if saver else ("idle", "")
        if self._loading_document:
            busy, detail = True, "Opening and validating the visual JSON; loading its text tracks and frame metadata…"
            self.save_status.set("Opening JSON…")
        elif self._opening_check:
            busy = True
            detail = detail if kind != "idle" else "Loading dictionaries and checking source/translation coverage before review…"
        else:
            busy = bool(saver and saver.pending and kind == "translation")
        if busy:
            self.activity_text.set(detail)
            self.activity_label.grid()
            if not self._spinning:
                self.spinner.pack(side="right", before=self.save_label, padx=4)
                self.spinner.start(70)
                self._spinning = True
        else:
            self.activity_label.grid_remove()
            if self._spinning:
                self.spinner.stop()
                self.spinner.pack_forget()
                self._spinning = False

    def refresh_coverage_cells(self):
        """Evidence completion must not discard an editor that changed during a save."""
        for track in self.session.document["tracks"]:
            if self.tree.exists(track["id"]):
                self.tree.item(track["id"], tags=(self.track_tag(track),))
                self.tree.set(track["id"], "source_dict", self.coverage_cell(track, "dictionary_review"))
                self.tree.set(track["id"], "target_dict", self.coverage_cell(track, "translation_dictionary_review"))
                self.tree.set(track["id"], "included", "Yes" if track.get("enabled", True) else "No")
                self.tree.set(track["id"], "short", "Yes" if self.short_status(track)[0] else "No")
        if self.identifier:
            self.included_var.set(self.session.track(self.identifier).get("enabled", True))

    def after_pending_saves(self, callback):
        if getattr(self, "_pending_transfers", 0):
            self.save_status.set("Finishing pending frame transfers…")
            self.root.after(50, lambda: self.after_pending_saves(callback))
            return
        session = getattr(self, "session", None)
        saver = session.save_queue if session else None
        if saver and saver.error:
            from tkinter import messagebox
            messagebox.showerror("Unsaved review", "Saving failed. Your edits remain in memory. Retry the save before closing or opening another file.", parent=self.root)
            return
        if saver and saver.pending:
            self._after_saves = callback
            self.save_status.set("Finishing pending saves…")
        else:
            callback()

    def transfer_frames_async(self, sources, frames, mode, completed, allow_ambiguous=False, matching=None):
        """Prepare off-thread; publish on Tk only against the snapshot we prepared."""
        import queue
        import threading
        session = self.session
        matching = copy.deepcopy(matching)
        results = queue.Queue()
        self._pending_transfers = getattr(self, "_pending_transfers", 0) + 1

        def start():
            original = session.document
            def worker():
                try:
                    result = session.prepare_frame_transfer(original, sources, frames, mode, allow_ambiguous, matching)
                    results.put((original, result, None))
                except Exception as error:
                    results.put((original, None, error))
            threading.Thread(target=worker, name="visual-frame-transfer", daemon=True).start()

        def poll():
            try:
                original, result, error = results.get_nowait()
            except queue.Empty:
                self.root.after(25, poll)
                return
            if error is None and session.document is not original:
                # Edits or completed translations arrived while preparing. Rebase
                # rather than overwrite them with an obsolete full-document copy.
                start()
                self.root.after(25, poll)
                return
            count = None
            try:
                if error is None:
                    count = session.commit_frame_transfer(*result)
            except Exception as failure:
                error = failure
            self._pending_transfers -= 1
            completed(count, error)

        start()
        self.root.after(25, poll)

    def hide_tooltip(self):
        if self._tooltip is not None:
            self._tooltip.destroy()
            self._tooltip = None

    def show_tooltip(self, widget):
        import tkinter as tk
        from tkinter import ttk
        self.hide_tooltip()
        tip = self._tooltip = tk.Toplevel(self.root)
        tip.wm_overrideredirect(True)
        tip.geometry(f"+{widget.winfo_rootx()-260}+{widget.winfo_rooty()+widget.winfo_height()+5}")
        ttk.Label(tip, text="Save your review, then run translate-video-text with\n--skip ocr --ocr-output pointing to this JSON.\nClick ⓘ for commands and workflow details.", padding=10).pack()

    def translation_help(self):
        import os
        import shlex
        import subprocess
        import sys
        self.hide_tooltip()
        document = self.session.document if self.session else {}
        media = document.get("source", {}).get("path", "VIDEO.mp4")
        source = document.get("source_language", "de")
        target = document.get("target_language", "en")
        path = str(self.session.path) if self.session else "REVIEWED.visual.json"
        arguments = [sys.executable, "-m", "video_audio_translator", "translate-video-text",
                    "--input", media, "--source-language", source, "--target-language", target,
                    "--skip", "ocr", "--ocr-output", path, "--translation-output", "NEW-TARGET.visual.json",
                    "--overwrite"]
        command = ("& " + subprocess.list2cmdline(arguments)) if os.name == "nt" else shlex.join(arguments)
        self.text_dialog("Start translation", "Save your review first. Run this command from the repository root; choose a NEW output JSON path different from your reviewed input. It translates and renders the video.\n\n" + command +
            "\n\nFor another language, change --target-language and the output JSON filename. A translated JSON can be your reviewed source: translation always uses corrected SOURCE text and its language, never the previous translation. Matching cache entries are reused.\n\nTo render saved translation edits without translating again, use --skip ocr --skip translate --translation-output YOUR-TRANSLATED.json with the matching target language.\n\nAdd --translated-audio PATH to replace the narration during rendering. Rerunning OCR rebuilds detections and replaces review decisions; keep --skip ocr to preserve them. For a fresh translation of one source label, use Translate again beside Translated; it reuses the backend/settings recorded in this JSON. OCR confidence filtering here only changes which rows are shown.")

    def text_dialog(self, title, text):
        import tkinter as tk
        from tkinter import ttk
        dialog = tk.Toplevel(self.root)
        dialog.title(title)
        dialog.geometry("760x420")
        dialog.transient(self.root)
        dialog.columnconfigure(0, weight=1)
        dialog.rowconfigure(0, weight=1)
        viewer = tk.Text(dialog, wrap="word", padx=12, pady=12)
        viewer.grid(row=0, column=0, sticky="nsew")
        scrollbar = ttk.Scrollbar(dialog, command=viewer.yview)
        scrollbar.grid(row=0, column=1, sticky="ns")
        viewer.configure(yscrollcommand=scrollbar.set)
        viewer.insert("1.0", text)
        viewer.configure(state="disabled")
        ttk.Button(dialog, text="Close", command=dialog.destroy).grid(row=1, column=0, pady=8)
        dialog.bind("<Escape>", lambda event: dialog.destroy())

    def show_reference(self, title):
        if self.session and self.identifier:
            track = self.session.track(self.identifier)
            self.text_dialog(title, self.reference_text(track,title) or "")

    @staticmethod
    def reference_text(track,title):
        return track.get("raw_text",track["text"]) if title == "Original OCR" else track.get("translated_text") if title == "Translated" else track["text"]

    def editor_changed(self, event=None):
        editor = event.widget if event is not None else self.editor
        if editor.edit_modified():
            if (editor is self.translation_editor and
                    editor.get("1.0", "end-1c") != getattr(self, "_editor_values", ("", "", ""))[1]):
                self._translation_manually_edited = True
            self.update_references()
            editor.edit_modified(False)

    def sync_translation_editor(self):
        """Show completed translations without discarding edits made during inference."""
        if not self.session or not self.identifier:
            return
        track = self.session.track(self.identifier)
        baseline = self._editor_values
        translated = track.get("translated_text", "")
        if (not track.get("_translation_request") and not track.get("review_translation_error")
                and translated != baseline[1]
                and self.translation_editor.get("1.0", "end-1c") == baseline[1]):
            self.translation_editor.delete("1.0", "end")
            self.translation_editor.insert("1.0", translated)
            self.translation_editor.edit_reset()
            self.translation_editor.edit_modified(False)
            self._editor_values = (baseline[0], translated, baseline[2])
            self._translation_manually_edited = False

    def update_references(self):
        track = self.session.track(self.identifier) if self.session and self.identifier else None
        edited = self.editor.get("1.0", "end-1c")
        target = self.session.document.get("target_language") if self.session else None
        can_translate = bool(track and target and track.get("language",self.session.document["source_language"]) != target)
        self.retranslate_button.configure(state="disabled" if self._translation_busy else "normal")
        if can_translate:
            self.retranslate_button.pack(side="right",padx=(6,0))
        else:
            self.retranslate_button.pack_forget()
        for title, (frame, label) in self.references.items():
            text = self.reference_text(track,title) if track else None
            if title == "Translated" and can_translate and text is None:
                text = "Not translated yet"
            if text is None or (title != "Translated" and text == edited):
                frame.grid_remove()
            else:
                label.configure(text=reference_preview(text))
                frame.grid()

    def translation_destroyed(self,event):
        if event.widget is self.root:
            self._load_generation += 1
            if self._load_poll is not None:
                self.root.after_cancel(self._load_poll)
                self._load_poll = None
        if event.widget is self.root and self._save_poll is not None:
            self.root.after_cancel(self._save_poll)
            self._save_poll = None
        if event.widget is self.root and self._translation_job is not None:
            self.root.after_cancel(self._translation_job)
            self._translation_job = None

    def ensure_save_worker(self):
        if self.session.save_queue is None:
            self.session.enable_background_saves(config_path=self.config_path, auto_install=self.auto_install)
        self.async_saves = True
        if self._save_poll is None:
            self._save_poll = self.root.after(50, self.poll_saves)

    def retranslate(self):
        from tkinter import messagebox
        if self._translation_busy or not self.session or not self.identifier:
            return
        track = self.session.track(self.identifier)
        source = self.editor.get("1.0", "end-1c").strip()
        language = self.language_var.get()
        manually_edited = (getattr(self, "_translation_manually_edited", False) or
                           self.translation_editor.get("1.0", "end-1c") != self._editor_values[1])
        if manually_edited and not messagebox.askyesno(
                "Overwrite manual translation?", "You edited the translation manually. Overwrite your manual edit?",
                parent=self.root):
            return
        try:
            self.ensure_save_worker()
            self.session.request_translation(self.identifier, source, language)
            self._translation_busy = True
            self.show_current()
            self._translation_manually_edited = False
            self.status.set(f"Queued translation for {self.identifier} using its recorded backend.")
        except Exception as error:
            messagebox.showerror("Could not translate again", str(error), parent=self.root)

    def sort_by(self, column):
        if not self.discard_allowed():
            return
        self.sort_reverse = not self.sort_reverse if column == self.sort_column else False
        self.sort_column = column
        self.refresh_list(preferred=self.identifier, force=True)

    @staticmethod
    def _frame_label(track):
        frame = track.get("review_frame", {})
        image = Path(frame.get("image") or "").stem
        timestamp = frame.get("timestamp")
        if image and type(timestamp) in (int, float):
            return f"{image} · {timestamp:.2f}s"
        if image:
            return image
        return f"{track['start']:.2f}s"

    def select_all(self, event=None):
        self.tree.selection_set(self.tree.get_children())
        return "break"

    def _set_range_anchor(self, event):
        row = self.tree.identify_row(event.y)
        if row:
            self._range_anchor = row

    def _reset_range_anchor(self, event):
        if event.state & 0x0001:  # Shift is handled by extend_selection.
            return
        self.root.after_idle(lambda: setattr(self, "_range_anchor", self.tree.focus()))

    def extend_selection(self, direction):
        children = list(self.tree.get_children())
        if not children:
            return "break"
        focused = self.tree.focus()
        if focused not in children:
            focused = self.identifier if self.identifier in children else children[0]
        if not getattr(self, "_range_anchor", None) or self._range_anchor not in children:
            self._range_anchor = focused
        next_index = max(0, min(len(children) - 1, children.index(focused) + direction))
        focused = children[next_index]
        anchor_index = children.index(self._range_anchor)
        first, last = sorted((anchor_index, next_index))
        self.tree.selection_set(children[first:last + 1])
        self.tree.focus(focused)
        self.tree.see(focused)
        return "break"

    def mac_context_menu(self, event):
        if self.root.tk.call("tk", "windowingsystem") == "aqua":
            return self.context_menu(event)

    def context_menu(self, event):
        row = self.tree.identify_row(event.y)
        self._context_track_id = row or self.identifier
        if row:
            changed = row != self.identifier
            if changed and not self.discard_allowed():
                return "break"
            if row not in self.tree.selection():
                self.tree.selection_set(row)
            self.tree.focus(row)
            self.identifier = row
            if changed:
                self.show_current()
        if self.tree.selection():
            try:
                self.menu.tk_popup(event.x_root, event.y_root)
            finally:
                self.menu.grab_release()
        return "break"

    def open_similar_texts(self):
        if not self.session or self._opening_check or not self.discard_allowed():
            return
        identifier = getattr(self,"_context_track_id",None) or self.identifier
        if not identifier:
            return
        self.show_current()
        current = getattr(self,"_text_similarity",None)
        if current is not None and current.window.winfo_exists():
            current.window.lift()
            return
        from .visual_text_similarity_ui import TextSimilarityReview
        self._text_similarity = TextSimilarityReview(self,identifier)

    def frame_action(self, action):
        from tkinter import messagebox
        from .visual_transfer import frames_for_transfer
        if not self.session or not self.discard_allowed():
            return
        identifier = getattr(self,"_context_track_id",None) or self.identifier
        if not identifier:
            return
        identifiers = (list(self.tree.selection()) or [identifier]) if action == "reject" else [identifier]
        names = list(dict.fromkeys(self.selected_frame_name(item) for item in identifiers))
        available = {item["name"]: item for item in frames_for_transfer(self.session.document)}
        if any(name not in available for name in names):
            messagebox.showinfo("Frame unavailable","This item has no recorded sample frame.",parent=self.root)
            return
        name = names[0]
        if action == "show":
            self.set_frame_filter(name)
        elif action == "reject":
            track_ids = list(dict.fromkeys(track_id for name in names
                                           for track_id in available[name]["track_ids"]))
            frames_label = names[0] if len(names) == 1 else f"{len(names)} selected frames:\n" + "\n".join(names)
            if not messagebox.askyesno("Reject frame text",
                    f"Reject all {len(track_ids)} text tracks in {frames_label}?\n\n"
                    "This includes items hidden by the current filters and applies to each track's entire saved duration. "
                    "Undo last save reverses the batch.",parent=self.root):
                return
            try:
                self.session.decide_many(track_ids,"rejected","text")
                self.refresh_list(force=True)
            except Exception as error:
                messagebox.showerror("Could not save review",str(error),parent=self.root)
        else:
            self.show_current()
            self.open_frames()
            browser = self._frame_browser
            browser.filter.set("All frames")
            browser.search.set("")
            browser.refresh()
            browser.tree.selection_set(name)
            browser.tree.focus(name)
            browser.tree.see(name)
            browser.show_frame()
            browser.open_transfer()

    def set_frame_filter(self,name):
        """Caller has already resolved unsaved edits; show every sample member."""
        self.show_current()
        self._defer_refresh = True
        try:
            self.search_regex.set(False)
            self.search_whole_word.set(False)
            self.search_match_case.set(False)
            self.filter_var.set("All")
            self.confidence_mode.set("At least")
            self.confidence_threshold.set("0")
            self.search.set(name)
        finally:
            self._defer_refresh = False
        self.refresh_list(force=True)

    def bulk_decide(self, action):
        from tkinter import messagebox
        if not self.session or not self.tree.selection():
            return
        identifiers = list(self.tree.selection())
        field = "text"
        if action == "accepted" and field == "translated_text" and any(
                not self.session.track(identifier).get(field) for identifier in identifiers):
            messagebox.showinfo("Missing translations", "Some selected entries have no translation. Switch to OCR text to accept their source text, or translate them first.", parent=self.root)
            return
        if not self.discard_allowed():
            return
        try:
            self.session.decide_many(identifiers, action, field,
                                     auto_translate=self.async_saves and self.session.document.get("stage") == "translated")
        except Exception as error:
            messagebox.showerror("Could not save review", str(error), parent=self.root)
            return
        self.refresh_list(force=True)
        verb = "Queued" if self.session.save_queue else "Saved"
        self.status.set(f"{verb} {len(identifiers)} selected texts: {action}. " + self.status.get())

    def load(self, path):
        if self.session and self.session.save_queue and self.session.save_queue.pending:
            self.after_pending_saves(lambda: self.load(path))
            return
        if self.session and self.session.save_queue and self.session.save_queue.error:
            self.after_pending_saves(lambda: self.load(path))
            return
        if self.async_loading:
            self.load_in_background(path)
            return
        self.install_session(ReviewSession(path, self.review_directory))

    def load_in_background(self, path):
        import queue
        import threading
        from tkinter import messagebox
        self._load_generation += 1
        generation = self._load_generation
        if self._load_poll is not None:
            self.root.after_cancel(self._load_poll)
        self._loading_document, self._opening_check = True, True
        self.identifier = None
        self.tree.delete(*self.tree.get_children())
        self.show_current()
        self.update_activity()
        results = queue.Queue()
        directory = self.review_directory
        def worker():
            try:
                results.put((ReviewSession(path, directory), None))
            except BaseException as error:
                results.put((None, error if isinstance(error, Exception) else RuntimeError(str(error))))
        threading.Thread(target=worker, daemon=True, name="visual-review-open").start()
        def poll():
            self._load_poll = None
            if generation != self._load_generation:
                return
            try:
                candidate, error = results.get_nowait()
            except queue.Empty:
                self._load_poll = self.root.after(50, poll)
                return
            self._loading_document = False
            try:
                if error:
                    raise error
                self.install_session(candidate)
            except Exception as failure:
                self._opening_check = False
                self.refresh_list(force=True)
                self.status.set(f"Could not open JSON: {failure}")
                messagebox.showerror("Could not open JSON", str(failure), parent=self.root)
            self.update_activity()
        self._load_poll = self.root.after(50, poll)

    def install_session(self, candidate):
        similar_texts = getattr(self,"_text_similarity",None)
        if similar_texts is not None and similar_texts.window.winfo_exists():
            similar_texts.window.destroy()
        self._text_similarity = None
        if self.async_saves:
            assessor = None
            if self.dictionary_check:
                from .visual_dictionary import DictionaryReview
                from .backend_registry import read_config
                assessor = DictionaryReview(read_config(self.config_path), config_path=self.config_path,
                                            auto_install=self._dictionary_auto_install)
            candidate.enable_background_saves(assessor, self.config_path, self.auto_install)
        if self._frame_browser is not None:
            if self._frame_browser.window.winfo_exists():
                self._frame_browser.window.destroy()
            self._frame_browser = None
        self.session = candidate
        self._sessions.append(candidate)
        self._save_message = ""
        self._review_backup_paths.add(self.session.backup_path)
        self.identifier = None
        self.language_box.configure(values=self.session.languages())
        self.path_label.configure(text=str(self.session.path))
        self._opening_check = bool(self.async_saves and self.dictionary_check)
        if self._opening_check:
            self.tree.delete(*self.tree.get_children())
            self.metadata.configure(text="Loading dictionaries and checking source/translation coverage…")
            self.status.set("Checking dictionary coverage before review; saved decisions are preserved.")
            self.session._commit()
        else:
            self.refresh_list()
        if self.session.document.get("stage") == "translated" and self.initial_field != "source":
            self.translation_editor.focus_set()
        else:
            self.editor.focus_set()
        self.update_activity()

    def dirty(self):
        if not self.session or not self.identifier:
            return False
        track = self.session.track(self.identifier)
        baseline = getattr(self, "_editor_values", (track["text"], track.get("translated_text", ""),
                                                    track.get("language", self.session.document["source_language"])))
        return (self.editor.get("1.0", "end-1c").strip() != baseline[0].strip() or
                self.translation_editor.get("1.0", "end-1c").strip() != baseline[1].strip() or
                self.language_var.get() != baseline[2])

    def discard_allowed(self):
        from tkinter import messagebox
        return not self.dirty() or messagebox.askyesno("Unsaved edits", "Discard edits that have not been accepted/saved?", parent=self.root)

    def open_file(self):
        from tkinter import filedialog, messagebox
        if not self.discard_allowed():
            return
        path = filedialog.askopenfilename(parent=self.root, title="Open visual-text JSON", filetypes=[("Visual JSON", "*.json")])
        if path:
            try:
                self.load(path)
            except Exception as error:
                messagebox.showerror("Could not open JSON", str(error), parent=self.root)

    def open_text_frame(self, event):
        row = self.tree.identify_row(event.y)
        if not row or not self.session or self._opening_check:
            return "break"
        if row != self.identifier:
            if not self.discard_allowed():
                return "break"
            self.identifier = row
            self.tree.selection_set(row)
            self.tree.focus(row)
            self.show_current()
        self.open_frames()
        return "break"

    def open_frames(self):
        if not self.session or self._opening_check or not self.discard_allowed():
            return
        name = self.selected_frame_name()
        if self._frame_browser is not None and self._frame_browser.window.winfo_exists():
            self._frame_browser.window.lift()
        else:
            self._frame_browser = FrameReviewWindow(self)
        if name:
            self._frame_browser.focus_frame(name)

    def search_frame_membership(self):
        from .visual_transfer import frames_for_transfer
        # Source edits and metric updates replace document snapshots but preserve
        # sample membership. Avoid rebuilding the full frame index on every save.
        signature = (id(self.session), id(self.session.document.get("frame_ocr")),
                     tuple(track["id"] for track in self.session.document["tracks"]))
        if getattr(self,"_search_frame_signature",None) != signature:
            self._search_frame_signature = signature
            self._search_frames = frames_for_transfer(self.session.document)
            self._search_frame_names = {}
            for frame in self._search_frames:
                for identifier in frame["track_ids"]:
                    self._search_frame_names.setdefault(identifier,[]).append(frame["name"])
        return self._search_frame_names

    def selected_frame_name(self, identifier=None):
        identifier = identifier or self.identifier
        if not self.session or not identifier:
            return None
        names = self.search_frame_membership().get(identifier,[])
        search = self.search.get().strip().casefold()
        exact = [name for name in names if search in (name.casefold(),Path(name).stem.casefold())]
        if len(exact) == 1:
            return exact[0]
        track = self.session.track(identifier)
        context = self.session.image_paths(track)[1]
        image = track.get("review_frame", {}).get("image") or track.get("review_image")
        return context.name if context else str(image or "").replace("\\","/").rsplit("/",1)[-1] or None

    def search_options_changed(self, option):
        if self._changing_search_options:
            return
        self._changing_search_options = True
        try:
            if option == "Regex" and self.search_regex.get():
                self.search_whole_word.set(False)
            elif option == "Whole word" and self.search_whole_word.get():
                self.search_regex.set(False)
        finally:
            self._changing_search_options = False
        self.refresh_list()

    def refresh_list(self, preferred=None, force=False):
        if getattr(self,"_defer_refresh",False):
            return
        if not self.session:
            return
        if self._opening_check:
            return
        if not force and not self.discard_allowed():
            return
        import math
        try:
            threshold = float(self.confidence_threshold.get())
            if not math.isfinite(threshold) or not 0 <= threshold <= 100:
                raise ValueError()
        except ValueError:
            self.status.set("Enter an OCR confidence threshold from 0 to 100 percent.")
            return
        from .visual_review_search import track_search
        search = self.search.get()
        try:
            matches_search = track_search(search, match_case=self.search_match_case.get(),
                                          whole_word=self.search_whole_word.get(),regex=self.search_regex.get())
        except ValueError as error:
            self.status.set(str(error))
            return
        selected = self.tree.selection()
        preferred = preferred or self.identifier
        self._loading = True
        self.tree.delete(*self.tree.get_children())
        mode = self.filter_var.get()
        ocr_threshold = self.current_thresholds()["ocr_confidence_percent"]
        extra_frames = self.search_frame_membership() if search else {}
        def sort_key(track):
            frame = track.get("review_frame", {})
            if self.sort_column in ("source_dict", "target_dict"):
                evidence = track.get("dictionary_review" if self.sort_column == "source_dict" else "translation_dictionary_review") or {}
                coverage = evidence.get("coverage_percent")
                # Missing coverage sorts last, in either direction.
                return coverage if coverage is not None else (-float("inf") if self.sort_reverse else float("inf"))
            return {"#0": track["id"].casefold(), "frame": (frame.get("image") or "", frame.get("timestamp", track["start"])),
                    "text": track["text"].casefold(),
                    "characters": len(track["text"]),
                    "included": track.get("enabled", True), "short": self.short_status(track)[0],
                    "confidence": track["confidence"]}[self.sort_column]
        columns = ["frame", "included", "short", "text", "characters", "confidence", "source_dict"]
        if any(track.get("translated_text") for track in self.session.document["tracks"]):
            columns.append("target_dict")
        self.tree.configure(displaycolumns=columns)
        for column, title in self.table_headings():
            self.tree.heading(column, text=title + ((" ▼" if self.sort_reverse else " ▲") if column == self.sort_column else ""))
        for track in sorted(self.session.document["tracks"], key=sort_key, reverse=self.sort_reverse):
            if mode == "Low OCR score" and track["confidence"] * 100 >= ocr_threshold:
                continue
            low_source = self.low_coverage(track.get("dictionary_review"))
            low_target = self.low_coverage(track.get("translation_dictionary_review"))
            if ((mode == "Low source coverage" and not low_source) or
                    (mode == "Low translation coverage" and not low_target) or
                    (mode == "Low coverage in either" and not (low_source or low_target))):
                continue
            if ((self.confidence_mode.get() == "Below" and track["confidence"] >= threshold/100) or
                    (self.confidence_mode.get() == "At least" and track["confidence"] < threshold/100)):
                continue
            status = track.get("review_status", "accepted" if track["reviewed"] and track["enabled"] else
                               "rejected" if not track["enabled"] else "pending")
            if ((mode == "Needs review" and not needs_review(track)) or
                    (mode == "Not reviewed" and track["reviewed"]) or
                    (mode == "Accepted" and status != "accepted") or
                    (mode == "Rejected" and status != "rejected")):
                continue
            if search and not any(matches_search(value) for value in
                                  (track["id"], track["text"],track.get("translated_text",""),
                                   *frame_references(track), *extra_frames.get(track["id"],[]))):
                continue
            self.tree.insert("", "end", iid=track["id"], text=track["id"],
                             values=(self._frame_label(track), " ".join(track["text"].splitlines())[:70],
                                     len(track["text"]), f"{track['confidence']:.1%}",
                                     self.coverage_cell(track, "dictionary_review"),
                                     self.coverage_cell(track, "translation_dictionary_review"),
                                     "Yes" if track.get("enabled", True) else "No",
                                     "Yes" if self.short_status(track)[0] else "No"),
                             tags=(self.track_tag(track),))
        pending = sum(needs_review(t) for t in self.session.document["tracks"])
        children = self.tree.get_children()
        self.item_count.configure(text=f"{len(children)} items")
        self.status.set(f"{pending} unresolved items · {len(children)} shown · Accept saves edited text; Included controls whether the region is used.")
        chosen = preferred if preferred in children else children[0] if children else None
        self.identifier = chosen
        if chosen:
            self._range_anchor = chosen
            retained = [identifier for identifier in selected if identifier in children]
            self.tree.selection_set(retained if chosen in retained else [chosen])
            self.tree.focus(chosen)
            self.tree.see(chosen)
        self.show_current()
        self._loading = False
        if self._frame_browser is not None and self._frame_browser.window.winfo_exists():
            self._frame_browser.refresh()

    def select(self, event=None):
        if self._loading or not self.tree.selection():
            return
        selected = self.tree.selection()
        chosen = self.tree.focus()
        if chosen not in selected:
            chosen = self.identifier if self.identifier in selected else selected[0]
        if chosen == self.identifier:
            return
        if not self.discard_allowed():
            self._loading = True
            self.tree.selection_set(self.identifier)
            self._loading = False
            return
        self.identifier = chosen
        self.show_current()

    def show_current(self):
        from PIL import Image
        scope = (self.session, self.identifier)
        if scope != getattr(self, "_translation_edit_scope", None):
            self._translation_manually_edited = False
            self._translation_edit_scope = scope
        self.editor.delete("1.0", "end")
        self.translation_editor.delete("1.0", "end")
        translated = bool(self.session and self.session.document.get("stage") == "translated")
        self.editor.master.columnconfigure(1, weight=1 if translated else 0,
                                           uniform="text_editors" if translated else "")
        for widget in (self.translation_title, self.translation_editor):
            widget.grid() if translated else widget.grid_remove()
        self._images = []
        self._current_image_data = {}
        if not self.session or not self.identifier:
            self._current_image_paths = {}
            self.included_var.set(False)
            self.included_box.configure(state="disabled")
            for label, _ in self.coverage_labels.values():
                label.grid_remove()
            self.metadata.configure(text="No items in this view. Select All to inspect unflagged regions.")
            self.crop_label.set_message("No crop selected")
            self.context_label.set_message("No context selected")
            self.update_references()
            self.field_hint.configure(text="")
            return
        track = self.session.track(self.identifier)
        self.included_var.set(track.get("enabled", True))
        self.included_box.configure(state="normal")
        self._current_image_paths = dict(zip(("crop", "context"), self.session.image_paths(track)))
        context_frame = None
        name = self.selected_frame_name()
        if name and self.search.get().strip().casefold() in (name.casefold(),Path(name).stem.casefold()):
            context_frame = next((frame for frame in self._search_frames if frame["name"] == name),None)
            if context_frame:
                candidates = [self.session.review_directory/name]
                if context_frame.get("image"):
                    candidates.extend([Path(context_frame["image"]),self.session.path.parent/Path(context_frame["image"])])
                self._current_image_paths["context"] = next((path for path in candidates if path.is_file()),None)
        available = bool(track.get("translated_text"))
        self.field_hint.configure(text="" if available else "No translation for this entry. Use Translate again when translation settings are recorded.")
        self.context_caption.configure(text="Context frame" if track.get("review_image") else
                                       "Context frame (matched by file timestamps for older JSON)")
        if context_frame:
            self.context_caption.configure(text=f"Context frame · {name}")
        self.editor.insert("1.0", track["text"])
        self.editor.edit_reset()
        self.translation_editor.insert("1.0", track.get("translated_text", ""))
        self.translation_editor.edit_reset()
        self.editor.edit_modified(False)
        self.translation_editor.edit_modified(False)
        self.language_var.set(track.get("language", self.session.document["source_language"]))
        self._editor_values = (track["text"], track.get("translated_text", ""), self.language_var.get())
        self.source_title.configure(text=f"Source text ({self.language_var.get()})")
        self.translation_title.configure(text=f"Translation ({self.session.document.get('target_language', '')})")
        self.language_box.configure(state="readonly")
        reasons = ", ".join(track["review_reasons"]) or "none"
        if track.get("rotation"):
            reasons += f"; upright recognition rotation: {track['rotation']}°"
        scores = track.get("language_evidence",{}).get("scores",{})
        language_evidence = " · dictionary Zipf: " + ", ".join(f"{lang} {value['mean_zipf']:.2f}" for lang,value in scores.items()) if scores else ""
        self.metadata.configure(text=f"{track['id']} · {track['start']:.2f}–{track['end']:.2f}s · OCR {track['confidence']:.2%}\nReview reasons: {reasons}{language_evidence}")
        short, count, minimum = self.short_status(track)
        self.metadata.configure(text=self.metadata.cget("text") +
            f"\nOutput: {'included' if track.get('enabled', True) else 'excluded'} · "
            f"{count} letters/digits; minimum {minimum} · Short: {'Yes' if short else 'No'}")
        current_frame = next((frame for frame in getattr(self, "_search_frames", []) if frame["name"] == name), None)
        if current_frame:
            from .visual_frame_text import current_frame_lengths
            members = set(current_frame["track_ids"])
            lengths = current_frame_lengths(region for region in self.session.document["tracks"] if region["id"] in members)
            self.metadata.configure(text=self.metadata.cget("text") +
                f"\nFrame characters: source {lengths['source_text_length']} · current translation {lengths['translation_text_length']}")
        discarded = track.get("automatic_discard")
        for key, (label, title) in self.coverage_labels.items():
            coverage = track.get(key) or {}
            if key == "translation_dictionary_review" and not track.get("translated_text"):
                label.grid_remove()
                continue
            if coverage.get("status") == "assessed":
                unknown = ", ".join(coverage["unknown_words"])
                value = (f"{coverage['coverage_percent']:.1f}% ({coverage['recognized_words']}/{coverage['assessed_words']} words)" +
                         (f"; unknown: {reference_preview(unknown)}" if unknown else ""))
            else:
                value = "— (" + coverage.get("status", "not assessed") + ")"
            label.configure(text=f"{title}: {value}", foreground="#000000" if self.low_coverage(coverage)
                            or coverage.get("status") != "assessed" else "#1b5e20")
            label.grid()
        if track.get("translation_outdated"):
            self.metadata.configure(text=self.metadata.cget("text") + "\nTranslation may be outdated: source text changed. Translate again or review the translation.")
        if track.get("review_translation_error"):
            self.metadata.configure(text=self.metadata.cget("text") + "\nLast translation error: " +
                                    reference_preview(track["review_translation_error"]))
        if discarded:
            self.metadata.configure(text=self.metadata.cget("text") +
                f"\nInitially discarded: OCR length {discarded['character_count']} < {discarded['minimum_characters']}. " +
                ("Accept to restore this region." if not track["enabled"] else "Restored by review."))
        self.update_references()
        for path, label in zip((self._current_image_paths["crop"],self._current_image_paths["context"]), (self.crop_label, self.context_label)):
            if path is None and not (label is self.context_label and context_frame):
                label.set_message("Image not available; use --review-directory if the folder moved.")
                continue
            try:
                if path is None:
                    from .visual_transfer_ui import frame_image
                    image = frame_image(self.session,context_frame)
                    self._current_image_data["context"] = image.copy()
                else:
                    with Image.open(path) as source:
                        image = source.convert("RGB")
                label.set_image(image)
            except (OSError, ValueError) as error:
                label.set_message(f"Could not load image: {error}")

    def open_image(self, kind):
        path = getattr(self, "_current_image_paths", {}).get(kind)
        memory = getattr(self,"_current_image_data",{}).get(kind)
        if (path is None or not path.is_file()) and memory is None:
            return
        import tkinter as tk
        from PIL import Image, ImageTk

        try:
            if memory is not None:
                original = memory.copy()
            else:
                with Image.open(path) as source:
                    original = source.convert("RGB")
        except (OSError, ValueError) as error:
            from tkinter import messagebox
            messagebox.showerror("Could not open image", str(error), parent=self.root)
            return
        window = tk.Toplevel(self.root)
        window.title(f"{kind.title()} image — {path.name if path else 'frame preview'}")
        screen_width = max(1, window.winfo_screenwidth()-100)
        screen_height = max(1, window.winfo_screenheight()-120)
        initial_scale = min(1, screen_width/original.width, screen_height/original.height)
        width, height = max(1, round(original.width*initial_scale)), max(1, round(original.height*initial_scale))
        window.geometry(f"{width}x{height}")
        window.minsize(min(120, width), min(80, height))
        window.resizable(True, True)
        # Canvas image items do not change the widget's requested size, avoiding
        # geometry feedback as the user resizes the image window.
        view = tk.Canvas(window, highlightthickness=0, background="#202020")
        view.pack(fill="both", expand=True)
        image_item = view.create_image(0, 0, anchor="center")

        def resize(event=None):
            width, height = max(1, view.winfo_width()), max(1, view.winfo_height())
            scale = min(width / original.width, height / original.height)
            shown = original.resize((max(1, round(original.width * scale)),
                                     max(1, round(original.height * scale))), Image.Resampling.LANCZOS)
            photo = ImageTk.PhotoImage(shown, master=window)
            view.coords(image_item, width/2, height/2)
            view.itemconfigure(image_item, image=photo)
            view.image = photo

        view.bind("<Configure>", resize)
        window.bind("<Escape>", lambda event: window.destroy())
        resize()

    def decide(self, action):
        from tkinter import messagebox
        if not self.session or not self.identifier:
            return
        children = self.tree.get_children()
        index = children.index(self.identifier)
        following = children[index+1] if index+1 < len(children) else None
        identifier = self.identifier
        try:
            self.session.decide_editors(identifier, action, self.editor.get("1.0", "end-1c"),
                                        self.translation_editor.get("1.0", "end-1c"), self.language_var.get(),
                                        auto_translate=self.async_saves and self.session.document.get("stage") == "translated",
                                        translation_edited=self.translation_editor.get("1.0", "end-1c").strip() != self._editor_values[1].strip())
            self._translation_busy = any(track.get("_translation_request") for track in self.session.document["tracks"])
        except Exception as error:
            messagebox.showerror("Could not save review", str(error), parent=self.root)
            return
        self.refresh_list(preferred=following, force=True)
        verb = "Queued" if self.session.save_queue else "Saved"
        self.status.set(f"{verb} {identifier}: {action}. Backup: {self.session.backup_path.name}. " + self.status.get())

    def accept(self):
        self.decide("accepted")

    def reject(self):
        self.decide("rejected")

    def undo(self):
        from tkinter import messagebox
        if self.session and self.discard_allowed():
            try:
                identifier = self.session.undo()
                self.refresh_list(preferred=identifier, force=True)
            except Exception as error:
                messagebox.showerror("Could not undo", str(error), parent=self.root)

    def navigate(self, offset):
        if not self.identifier or not self.discard_allowed():
            return
        items = self.tree.get_children()
        self.identifier = items[max(0,min(len(items)-1,items.index(self.identifier)+offset))]
        self.tree.selection_set(self.identifier)
        self.tree.see(self.identifier)
        self.show_current()

    def close(self):
        if self.discard_allowed():
            self.after_pending_saves(self._finish_close)

    def _finish_close(self):
        try:
            self.cleanup_backups()
        except OSError as error:
            from tkinter import messagebox
            messagebox.showerror("Could not remove review backup", str(error), parent=self.root)
            return
        for session in getattr(self, "_sessions", []):
            if session.save_queue:
                session.save_queue.shutdown(wait=False)
        self._closed = True
        self.root.destroy()

    def cleanup_backups(self):
        """Backups last for the GUI session, including previously opened files."""
        for path in self._review_backup_paths:
            path.unlink(missing_ok=True)


class FrameReviewWindow:
    """Browse saved samples independently of the cropped-text review filters."""

    def __init__(self, owner):
        import tkinter as tk
        from tkinter import ttk
        self.owner, self.session = owner, owner.session
        self.window = tk.Toplevel(owner.root)
        self.root = self.window
        self.window.title("Review complete frames")
        self.window.geometry("1160x780")
        self.window.minsize(900, 600)
        self.frames = {item["name"]: item for item in frame_index(self.session.document)}
        self.similar_names, self.similar_source = None,None
        self._similar_poll = None
        self._similar_generation = 0
        self._navigation_frame = None
        self.tracks = {track["id"]: track for track in self.session.document["tracks"]}
        self._thumbnails, self._thumbnail_job = {}, None
        self._current_image_paths = {}
        self.window.columnconfigure(0, weight=1)
        self.window.rowconfigure(1, weight=1)
        controls = ttk.Frame(self.window, padding=8)
        controls.grid(row=0, column=0, sticky="ew")
        self.filter = tk.StringVar(value="All frames")
        modes = ttk.Combobox(controls, textvariable=self.filter, state="readonly", width=23,
                            values=["All frames", "Needs review", "No review needed", "All text rejected"])
        modes.pack(side="left")
        modes.bind("<<ComboboxSelected>>", lambda event: self.refresh())
        ttk.Label(controls, text="Search frame / text:").pack(side="left", padx=8)
        self.search = tk.StringVar()
        ttk.Entry(controls, textvariable=self.search).pack(side="left", fill="x", expand=True)
        self.search.trace_add("write", lambda *args: self.refresh())
        self.count = ttk.Label(controls)
        self.count.pack(side="right", padx=8)
        self.similar_only = tk.BooleanVar(value=False)
        self.similar_switch = ttk.Checkbutton(controls,text="Show similar frames",variable=self.similar_only,
                                              command=self.toggle_similar,state="disabled")
        self.similar_switch.pack(side="right",padx=8)
        self.similar_caption = ttk.Label(controls,text="",wraplength=1000)
        self.similar_caption.pack(side="bottom",fill="x")
        body = ttk.Panedwindow(self.window, orient="horizontal")
        body.grid(row=1, column=0, sticky="nsew", padx=8)
        left, right = ttk.Frame(body), ttk.Frame(body)
        body.add(left, weight=1)
        body.add(right, weight=2)
        left.columnconfigure(0, weight=1)
        left.rowconfigure(0, weight=1)
        style = f"FrameReview{id(self)}.Treeview"
        ttk.Style(self.window).configure(style, rowheight=62)
        self.tree = ttk.Treeview(left, columns=("name", "time", "total", "pending"),
                                 show="tree headings", selectmode="extended", style=style)
        self.tree.tag_configure("accepted", foreground="#000000", background=REVIEW_OK_BACKGROUND)
        self.tree.tag_configure("copy-source", foreground="#000000", background=COPY_SOURCE_BACKGROUND)
        bind_table_boundaries(self.tree)
        self.tree.heading("#0", text="Image")
        self.tree.column("#0", width=96, stretch=False)
        for column, title, width in (("name", "Frame", 135), ("time", "Seconds", 65),
                                      ("total", "Texts", 45), ("pending", "Unresolved", 75)):
            self.tree.heading(column, text=title)
            self.tree.column(column, width=width, stretch=column == "name")
        self.tree.grid(row=0, column=0, sticky="nsew")
        scroll = ttk.Scrollbar(left, orient="vertical", command=self.tree.yview)
        scroll.grid(row=0, column=1, sticky="ns")
        def scrolled(first, last):
            scroll.set(first, last)
            self.schedule_thumbnails()
        self.tree.configure(yscrollcommand=scrolled)
        self.tree.bind("<<TreeviewSelect>>", self.show_frame)
        self.tree.bind("<Double-Button-1>", self.return_to_texts)
        self.tree.bind("<Configure>", lambda event: self.schedule_thumbnails())
        self.tree.bind("<Control-a>", self.select_all)
        self.frame_menu = tk.Menu(self.tree, tearoff=False)
        self.frame_menu.add_command(label="Reject all text in this frame", command=self.reject)
        self.frame_menu.add_command(label="Frame -> similar frame(s)", command=self.open_transfer)
        self.frame_menu.add_command(label="Frame -> selected frame(s)", command=self.start_copy_mode)
        self.tree.bind("<Button-3>", self.context_menu)
        right.columnconfigure(0, weight=1)
        right.rowconfigure(1, weight=1)
        self.caption = ttk.Label(right, text="Select a frame", wraplength=600, padding=8)
        self.caption.grid(row=0, column=0, sticky="ew")
        self.preview = ttk.Label(right, anchor="center")
        self.preview.grid(row=1, column=0, sticky="nsew")
        self.preview.bind("<Double-Button-1>", lambda event: ReviewWindow.open_image(self, "context"))
        self.note = ttk.Label(right, wraplength=600, padding=8,
            text="Rejecting a frame disables its text tracks for their entire saved durations, including adjacent frames. Double-click the image to enlarge it.")
        self.note.grid(row=2, column=0, sticky="ew")
        buttons = ttk.Frame(self.window, padding=8)
        buttons.grid(row=2, column=0, sticky="ew")
        ttk.Button(buttons, text="Reject all text in selected frames", command=self.reject).pack(side="left")
        ttk.Button(buttons, text="Undo last save", command=owner.undo).pack(side="left", padx=8)
        from .visual_transfer_ui import tooltip, LAYOUT_NOTE
        self.transfer_button = ttk.Button(buttons,text="Frame -> similar frame(s)",command=self.open_transfer)
        self.transfer_button.pack(side="left",padx=8)
        tooltip(self.transfer_button,"Transfer frame OCR to similar frames")
        self.copy_source = None
        self._copy_busy = False
        self.copy_button = ttk.Button(buttons, text="Copy to selected frames", command=self.copy_to_selected_frames)
        self.cancel_copy_button = ttk.Button(buttons, text="Cancel copy", command=self.cancel_copy_mode)
        import tkinter.font as tkfont
        self.copy_font = tkfont.nametofont("TkDefaultFont").copy()
        self.copy_font.configure(weight="bold")
        self.copy_notice = tk.Label(self.window,
            text='Copy mode: select frames and click "Copy to selected frames."',
            foreground="black", background=REVIEW_OK_BACKGROUND, font=self.copy_font, padx=10, pady=8)
        transfer_info = ttk.Label(buttons,text="ⓘ",font=("TkDefaultFont",14),cursor="hand2",takefocus=True)
        transfer_info.pack(side="left")
        tooltip(transfer_info,LAYOUT_NOTE)
        self.selected_transfer_button = ttk.Button(buttons, text="Frame -> selected frame(s)",
                                                   command=self.start_copy_mode)
        self.selected_transfer_button.pack(side="left", padx=8)
        ttk.Button(buttons, text="Close", command=self.window.destroy).pack(side="right")
        self.window.bind("<Destroy>", self.destroyed, add="+")
        self.refresh()

    def start_copy_mode(self):
        from .visual_transfer import frames_for_transfer, frame_regions, region_matching_settings
        if self._copy_busy or not self.owner.discard_allowed():
            return
        name = self.tree.focus()
        source = next((frame for frame in frames_for_transfer(self.session.document)
                       if frame["name"] == name), None)
        if source is None:
            return
        self.owner.show_current()
        self.copy_source = (self.session, name, copy.deepcopy(frame_regions(self.session.document, source)),
                            copy.deepcopy(region_matching_settings(self.session.document)))
        self.copy_notice.configure(text=f'Copy mode: select frames and click "Copy to selected frames."\nSource frame: {name}')
        self.copy_notice.grid(row=3, column=0, sticky="ew", padx=8, pady=(0, 8))
        self.copy_button.pack(side="left", after=self.transfer_button, padx=(0, 8))
        self.cancel_copy_button.pack(side="left", after=self.copy_button, padx=(0, 8))
        self.refresh_frame_tags()
        self.owner.status.set(f"Copy source: {name}. Select destination frames, then click Copy to selected frames.")

    def cancel_copy_mode(self):
        if self._copy_busy:
            return
        self.copy_source = None
        self.copy_notice.grid_remove()
        self.copy_button.pack_forget()
        self.cancel_copy_button.pack_forget()
        self.refresh_frame_tags()

    def refresh_frame_tags(self):
        """Keep the frozen copy source visible as selection/focus moves elsewhere."""
        source = self.copy_source
        source_name = source[1] if source and source[0] is self.session else None
        for name in self.tree.get_children():
            tracks = [self.tracks[identifier] for identifier in self.frames[name]["track_ids"]]
            accepted = bool(tracks) and all(
                track.get("enabled", True) and track.get("reviewed", False)
                and track.get("review_status", "accepted") == "accepted"
                for track in tracks)
            tag = "copy-source" if name == source_name else "accepted" if accepted else ""
            self.tree.item(name, tags=(tag,) if tag else ())
            self.tree.set(name, "name", Path(name).stem + (" [COPY SOURCE]" if name == source_name else ""))

    def copy_to_selected_frames(self):
        from tkinter import messagebox
        from .visual_transfer import frames_for_transfer
        if self._copy_busy or self.copy_source is None or not self.owner.discard_allowed():
            return
        session, source_name, sources, matching = self.copy_source
        if session is not self.owner.session:
            self.cancel_copy_mode()
            return
        selected = set(self.tree.selection()) - {source_name}
        frames = [frame for frame in frames_for_transfer(session.document) if frame["name"] in selected]
        if not frames:
            self.owner.status.set("Select at least one destination frame other than the copy source.")
            return
        self._copy_busy = True
        self.copy_button.configure(state="disabled")
        self.cancel_copy_button.configure(state="disabled")

        def completed(count, error):
            self._copy_busy = False
            if self.window.winfo_exists():
                self.copy_button.configure(state="normal")
                self.cancel_copy_button.configure(state="normal")
            if error is not None:
                messagebox.showerror("Could not copy frame", str(error), parent=self.owner.root)
                return
            if self.window.winfo_exists():
                self.cancel_copy_mode()
            self.owner.refresh_list(force=True)
            self.owner.status.set(f"Copied {source_name} to {len(frames)} selected frames. Undo last save reverses this batch.")

        if self.owner.async_saves:
            self.owner.transfer_frames_async(sources, frames, "replace_layout", completed,
                                             allow_ambiguous=True, matching=matching)
        else:
            try:
                count = session.transfer_frames(sources, frames, "replace_layout", allow_ambiguous=True, matching=matching)
            except Exception as error:
                completed(None, error)
            else:
                completed(count, None)

    def open_transfer(self):
        if self._copy_busy or self.tree.focus() not in self.frames or not self.owner.discard_allowed():
            return
        self.cancel_copy_mode()
        self.owner.show_current()
        from .visual_transfer_ui import TransferDialog
        self.transfer_dialog = TransferDialog(self)

    def focus_frame(self,name):
        from .visual_transfer import frames_for_transfer
        self.stop_similar()
        self.similar_only.set(False)
        self._navigation_frame = next((frame for frame in frames_for_transfer(self.session.document) if frame["name"] == name),None)
        self.filter.set("All frames")
        self.search.set("")
        self.refresh()
        if self.tree.exists(name):
            self.tree.selection_set(name)
            self.tree.focus(name)
            self.tree.see(name)
            self.show_frame()

    def return_to_texts(self,event):
        name = self.tree.identify_row(event.y)
        if not name or not self.owner.discard_allowed():
            return "break"
        self.owner.set_frame_filter(name)
        self.owner.root.lift()
        self.window.destroy()
        return "break"

    def stop_similar(self):
        self._similar_generation += 1
        if self._similar_poll is not None:
            self.window.after_cancel(self._similar_poll)
            self._similar_poll = None
        self.similar_names, self.similar_source = None,None
        if self.similar_caption.winfo_exists():
            self.similar_caption.configure(text="")

    def toggle_similar(self):
        if not self.similar_only.get():
            self.stop_similar()
            self.refresh()
            return
        selected = self.tree.selection()
        if len(selected) != 1:
            self.similar_only.set(False)
            return
        import queue
        import threading
        from .visual_transfer import frames_for_transfer,combined_similar_frames,frame_similarity_settings
        self.stop_similar()
        frames = frames_for_transfer(self.session.document)
        self.similar_source = next(frame for frame in frames if frame["name"] == selected[0])
        source = self.similar_source
        settings = frame_similarity_settings(self.session.document)
        metrics = [key for key in ("rectangles","text") if settings[key]]
        description = f" {settings['operator']} ".join(metrics)
        self.similar_names = {source["name"]}
        self._similar_frames = {frame["name"]:frame for frame in frames}
        self._similar_index_fingerprint = self.session.fingerprint
        self.similar_caption.configure(text=f"Finding similar frames to {source['name']} ({description})…")
        generation = self._similar_generation
        results = queue.Queue()
        def worker():
            try:
                results.put((combined_similar_frames(source,frames,settings),None))
            except Exception as error:
                results.put((None,error))
        threading.Thread(target=worker,daemon=True).start()
        self.filter.set("All frames")
        self.search.set("")
        self.refresh()
        def poll():
            self._similar_poll = None
            if generation != self._similar_generation or not self.window.winfo_exists():
                return
            try:
                matches,error = results.get_nowait()
            except queue.Empty:
                self._similar_poll = self.window.after(50,poll)
                return
            if error is not None:
                self.similar_only.set(False)
                self.stop_similar()
                self.refresh()
                self.similar_caption.configure(text=str(error))
                return
            self.similar_names = {source["name"]} | {frame["name"] for frame in matches}
            self.similar_caption.configure(text=f"Source: {source['name']} · {len(matches)} similar frames + source · {description} · selection does not change this source")
            self.refresh()
        self._similar_poll = self.window.after(50,poll)

    def context_menu(self, event):
        name = self.tree.identify_row(event.y)
        if not name:
            return "break"
        if name not in self.tree.selection():
            self.tree.selection_set(name)
        self.tree.focus(name)
        self.show_frame()
        self.frame_menu.entryconfigure(0,label="Reject all text in selected frames" if len(self.tree.selection()) > 1
                                       else "Reject all text in this frame")
        try:
            self.frame_menu.tk_popup(event.x_root,event.y_root)
        finally:
            self.frame_menu.grab_release()
        return "break"

    def destroyed(self, event):
        if event.widget is self.window:
            self.stop_similar()
        if event.widget is self.window and self._thumbnail_job is not None:
            self.window.after_cancel(self._thumbnail_job)
            self._thumbnail_job = None

    def image_path(self, frame):
        if not frame.get("image"):
            return None
        path = Path(frame["image"])
        return next((candidate for candidate in (self.session.review_directory/frame["name"], path,
                    self.session.path.parent/path) if candidate.is_file()), None)

    def select_all(self, event=None):
        self.tree.selection_set(self.tree.get_children())
        return "break"

    def refresh(self):
        self.session = self.owner.session
        self.frames = {item["name"]: item for item in frame_index(self.session.document)}
        if self._navigation_frame is not None:
            self.frames.setdefault(self._navigation_frame["name"],self._navigation_frame)
        if self.similar_names is not None:
            if self._similar_index_fingerprint != self.session.fingerprint:
                from .visual_transfer import frames_for_transfer
                self._similar_frames = {frame["name"]:frame for frame in frames_for_transfer(self.session.document)}
                self._similar_index_fingerprint = self.session.fingerprint
            self.frames.update({name:self._similar_frames[name] for name in self.similar_names if name in self._similar_frames})
        self.tracks = {track["id"]:track for track in self.session.document["tracks"]}
        for frame in self.frames.values():
            frame["track_ids"] = [identifier for identifier in frame["track_ids"] if identifier in self.tracks]
        selected, focused = self.tree.selection(), self.tree.focus()
        self.tree.delete(*self.tree.get_children())
        self._thumbnails.clear()
        search, mode = self.search.get().casefold(), self.filter.get()
        for name, frame in self.frames.items():
            if self.similar_names is not None and name not in self.similar_names:
                continue
            tracks = [self.tracks[identifier] for identifier in frame["track_ids"]]
            pending = sum(needs_review(track) for track in tracks)
            if ((mode == "Needs review" and not pending) or
                    (mode == "No review needed" and pending) or
                    (mode == "All text rejected" and any(track["enabled"] for track in tracks))):
                continue
            if search and not any(search in value.casefold() for value in
                    [name] + [track.get("translated_text", track["text"]) for track in tracks]):
                continue
            self.tree.insert("", "end", iid=name, values=(Path(name).stem, f"{frame['timestamp']:.2f}", len(tracks), pending))
        children = self.tree.get_children()
        self.count.configure(text=f"{len(children)} frames")
        self.refresh_frame_tags()
        retained = [name for name in selected if name in children]
        chosen = focused if focused in children else children[0] if children else None
        if chosen:
            self.tree.selection_set(retained or [chosen])
            self.tree.focus(chosen)
        self.show_frame()
        self.schedule_thumbnails()
        candidate = getattr(self,"candidate_review",None)
        if candidate is not None and candidate.window.winfo_exists():
            candidate.refresh_states()

    def schedule_thumbnails(self):
        if self._thumbnail_job is None and self.window.winfo_exists():
            self._thumbnail_job = self.window.after(80, self.load_thumbnails)

    def load_thumbnails(self):
        from PIL import Image, ImageTk
        self._thumbnail_job = None
        if not self.window.winfo_exists():
            return
        visible = set()
        # Identify rows at viewport coordinates; do not scan thousands of samples.
        for y in range(0, self.tree.winfo_height(), 20):
            name = self.tree.identify_row(y)
            if name:
                visible.add(name)
        for name in set(self._thumbnails)-visible:
            if self.tree.exists(name):
                self.tree.item(name, image="")
            del self._thumbnails[name]
        for name in visible-set(self._thumbnails):
            path = self.image_path(self.frames[name])
            if path is None:
                continue
            try:
                with Image.open(path) as source:
                    image = source.convert("RGB")
                image.thumbnail((90, 55))
                self._thumbnails[name] = ImageTk.PhotoImage(image, master=self.window)
                self.tree.item(name, image=self._thumbnails[name])
            except (OSError, ValueError):
                pass

    def show_frame(self, event=None):
        from PIL import Image, ImageTk
        self._current_image_data = {}
        self.similar_switch.configure(state="normal" if self.similar_only.get() or len(self.tree.selection()) == 1 else "disabled")
        name = self.tree.focus()
        if name not in self.frames or not self.tree.get_children():
            self.caption.configure(text="No frames in this view")
            self.preview.configure(image="", text="No frame selected")
            self.preview.image = None
            self._current_image_paths = {}
            return
        frame = self.frames[name]
        tracks = [self.tracks[identifier] for identifier in frame["track_ids"]]
        from .visual_frame_text import current_frame_lengths
        lengths = current_frame_lengths(tracks)
        self.caption.configure(text=f"{name} · {frame['timestamp']:.2f}s · {len(tracks)} text tracks · "
                               f"{sum(needs_review(track) for track in tracks)} unresolved · "
                               f"source {lengths['source_text_length']} / current translation {lengths['translation_text_length']} chars")
        path = self.image_path(frame)
        self._current_image_paths = {"context": path}
        try:
            if path is None:
                from .visual_transfer_ui import frame_image
                image = frame_image(self.session,frame)
                self._current_image_data["context"] = image.copy()
            else:
                with Image.open(path) as source:
                    image = source.convert("RGB")
            image.thumbnail((720, 540))
            photo = ImageTk.PhotoImage(image, master=self.window)
            self.preview.configure(image=photo, text="")
            self.preview.image = photo
        except (OSError, ValueError) as error:
            self.preview.configure(image="", text=str(error))
            self.preview.image = None

    def reject(self):
        from tkinter import messagebox
        selected = self.tree.selection()
        identifiers = list(dict.fromkeys(identifier for name in selected for identifier in self.frames[name]["track_ids"]))
        if not identifiers or not self.owner.discard_allowed():
            return
        if not messagebox.askyesno("Reject frame text",
                f"Reject all {len(identifiers)} text tracks in {len(selected)} selected frames?\n\n"
                "This disables each track for its entire saved duration, including adjacent frames. "
                "Undo last save reverses the complete batch.", parent=self.window):
            return
        try:
            self.session.decide_many(identifiers, "rejected", "text")
        except Exception as error:
            messagebox.showerror("Could not save review", str(error), parent=self.window)
            return
        self.owner.refresh_list(force=True)


def run_visual_review(args):
    from .video_translation import ensure_packages
    ensure_packages({"Pillow": ("PIL", "Pillow>=11,<13")}, args.auto_install)
    try:
        import tkinter as tk
    except ImportError as error:
        raise ValueError("This GUI needs Python Tcl/Tk support. On Windows enable Tcl/Tk in Python setup; on Linux install python3-tk; on macOS use a Python build with Tk support.") from error
    root = tk.Tk()
    window = None
    try:
        window = ReviewWindow(root, args.input, args.review_directory, args.field,
                              config_path=getattr(args,"config_path",None),auto_install=args.auto_install,
                              dictionary_check=getattr(args, "dictionary_check", True), async_saves=True, async_loading=True)
        root.mainloop()
    finally:
        if window is not None:
            for session in window._sessions:
                if session.save_queue:
                    session.save_queue.shutdown()
            try:
                if not any(s.save_queue and s.save_queue.error for s in window._sessions):
                    window.cleanup_backups()
            except OSError as error:
                import sys
                print(f"Warning: could not remove review backup: {error}", file=sys.stderr)
        try:
            root.destroy()
        except tk.TclError:
            pass
    return 0
