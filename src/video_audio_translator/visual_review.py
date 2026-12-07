"""Local visual-text review with ordered background translation and persistence."""

import copy
import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from bisect import bisect_left
from datetime import datetime, timezone
from pathlib import Path

from .visual_review_widgets import bind_table_range_selection, nearest_visible_item, HorizontalActionGroup
from .gui_widgets import SelectableLabel, copyable_control
from .visual_review_render import preview_languages


INFORMATIONAL_REASONS = {"moving-text", "complex-background", "low-contrast", "rotated-text"}
REVIEW_OK_BACKGROUND = "#90ee90"
REVIEW_EMPTY_BACKGROUND = "#ffe3e3"
COPY_SOURCE_BACKGROUND = "#ffd966"
REVIEW_FILTERS = ("Needs review", "Low OCR score", "Low source coverage", "Low translation coverage",
                  "Low coverage in either", "Not reviewed", "All", "Accepted", "Rejected",
                  "Merged", "Merge candidates (vertical)", "Merge candidates (horizontal)", "Overlapping elements",
                  "Harmonization candidates", "Harmonization masters", "Harmonization subordinates")
TRANSLATION_FILTERS = ("Missing translation", "Outdated translation")


def frame_timestamp(seconds):
    """Format centiseconds after rounding, including minute/hour rollover."""
    total = round(seconds * 100)
    hours, remainder = divmod(total, 360000)
    minutes, remainder = divmod(remainder, 6000)
    whole_seconds, hundredths = divmod(remainder, 100)
    return f"{hours:02d}:{minutes:02d}:{whole_seconds:02d}.{hundredths:02d}"


def has_translation_languages(document):
    return bool(document.get("source_language") and document.get("target_language")
                and document["source_language"] != document["target_language"])


def matches_translation_filter(document, track, mode):
    """Included source-language regions requiring translation attention."""
    if not has_translation_languages(document) or not track.get("enabled", True):
        return False
    if track.get("language", document["source_language"]) == document["target_language"]:
        return False
    if mode == "Missing translation":
        return not (track.get("translated_text") or "").strip()
    return bool(track.get("translation_outdated"))


def needs_review(track):
    if (track.get('auto_rejection_review') and not track.get('reviewed') and not track.get('done')
            and not track.get('merge_hidden') and not track.get('copy_backup')):
        return True
    return bool(not track.get("merge_hidden") and track.get("enabled", True) and not track.get("done", False) and
                not track.get("reviewed", False) and
                (set(track.get("review_reasons", [])) - INFORMATIONAL_REASONS or track.get("unclear")))


def frames_with_parent_children(document, frame_names):
    """Include every configured child frame when a parent frame is rejected."""
    from .visual_frame_similarity import frame_parent_map
    _, parents = frame_parent_map(document)
    expanded = list(dict.fromkeys(frame_names))
    for name in list(expanded):
        expanded.extend(child for child in parents.get(name, []) if child not in expanded)
    return list(dict.fromkeys(expanded))


def confirm_with_scrollable_list(parent, title, message, items, confirm_label="Confirm"):
    """Show a bounded modal confirmation with a scrollable list of affected frames."""
    import tkinter as tk
    from tkinter import ttk

    dialog = tk.Toplevel(parent)
    dialog.title(title)
    dialog.transient(parent)
    dialog.resizable(True, True)
    dialog.columnconfigure(0, weight=1)
    dialog.rowconfigure(1, weight=1)
    result = {"confirmed": False}
    ttk.Label(dialog, text=message, wraplength=620, padding=12).grid(
        row=0, column=0, columnspan=2, sticky="ew")
    visible_rows = min(20, max(1, len(items)))
    listing = tk.Listbox(dialog, height=visible_rows, width=90, exportselection=False)
    listing.grid(row=1, column=0, sticky="nsew", padx=(12, 0), pady=(0, 8))
    scrollbar = ttk.Scrollbar(dialog, orient="vertical", command=listing.yview)
    scrollbar.grid(row=1, column=1, sticky="ns", padx=(0, 12), pady=(0, 8))
    listing.configure(yscrollcommand=scrollbar.set)
    for item in items:
        listing.insert("end", item)
    buttons = ttk.Frame(dialog, padding=(12, 4, 12, 12))
    buttons.grid(row=2, column=0, columnspan=2, sticky="ew")
    ttk.Button(buttons, text="Cancel", command=dialog.destroy).pack(side="right")

    def confirm():
        result["confirmed"] = True
        dialog.destroy()

    ttk.Button(buttons, text=confirm_label, command=confirm).pack(side="right", padx=(0, 8))
    dialog.bind("<Escape>", lambda event: dialog.destroy())
    dialog.bind("<Return>", lambda event: confirm())
    dialog.update_idletasks()
    width = min(max(dialog.winfo_reqwidth(), 620), max(620, parent.winfo_screenwidth() - 80))
    height = min(dialog.winfo_reqheight(), max(420, parent.winfo_screenheight() - 120))
    dialog.geometry(f"{width}x{height}")
    dialog.grab_set()
    dialog.focus_set()
    parent.wait_window(dialog)
    return result["confirmed"]


def reference_preview(text):
    return text[:100] + "..." if len(text) > 200 or text.count("\n") > 2 else text


def frame_references(track, *, include_inactive=False):
    """Every saved frame that observed a track, including its initial frame."""
    from .visual_timeline import active_at
    if track.get("copy_backup", False) or track.get("merge_hidden", False):
        return {}
    references = {}
    initial = track.get("review_frame", {})
    for image, timestamp in [(track.get("review_image"), track["start"]),
                             (initial.get("image"), initial.get("timestamp", track["start"]))] + [
            (item.get("sample_image"), item.get("timestamp", track["start"]))
            for item in track.get("observations", [])]:
        if image and (include_inactive or active_at(track, timestamp)):
            name = str(image).replace("\\", "/").rsplit("/", 1)[-1]
            references[name] = {"image": image, "timestamp": timestamp}
    return references


def frame_index(document):
    frames = {}
    tracks_by_time = {}
    inferred_by_time = {}
    for track in document["tracks"]:
        inventory_track = {key: value for key, value in track.items() if key not in ("display_spans", "copy_backup")}
        for name, reference in frame_references(inventory_track, include_inactive=True).items():
            entry = frames.setdefault(name, dict(reference, name=name, track_ids=[]))
            entry["track_ids"].append(track["id"])
        for observation in track.get("observations", []):
            identifiers = tracks_by_time.setdefault(observation.get("timestamp"), [])
            if track["id"] not in identifiers:
                identifiers.append(track["id"])
        for observation in track.get("inserted_observations", []):
            identifiers = tracks_by_time.setdefault(observation.get("timestamp"), [])
            if track["id"] not in identifiers:
                identifiers.append(track["id"])
            inferred_by_time.setdefault(observation["timestamp"], []).append(track["id"])
    # Sample identity and membership do not depend on exported JPEGs.
    for record in document.get("frame_ocr", {}).get("frames", []):
        image = record.get("image")
        name = str(image).replace("\\", "/").rsplit("/", 1)[-1] if image else record["id"] + ".jpg"
        entry = frames.setdefault(name, {"name": name, "track_ids": []})
        entry.update(record)
        entry["track_ids"] = tracks_by_time.get(record["timestamp"], entry["track_ids"])
        entry["inferred_track_ids"] = inferred_by_time.get(record["timestamp"], [])
    from .visual_timeline import timeline_membership
    # Hidden occurrences remain editable/restorable in review.
    timeline_membership(list(frames.values()), document["tracks"], include_hidden=True)
    return sorted(frames.values(), key=lambda item: (item["timestamp"], item["name"]))


class ReviewAction(list):
    """An action reference retained by the open frame transfer dialog."""

    def __init__(self, undo):
        super().__init__((key, None) for key, _ in undo)
        self.applied = True


class ReviewSession:
    def __init__(self, path, review_directory=None, config_path=None, *, use_sqlite=False):
        from .video_translation import parse_json_bytes, validate_visual

        self.path = Path(path).expanduser().resolve()
        self.config_path = config_path
        from .visual_review_store import ReviewStore
        from .visual_review_serialization import ReviewTimestampCache
        sqlite_input = self.path.suffix.lower() in (".sqlite", ".sqlite3")
        self.store = ReviewStore(self.path if sqlite_input else ReviewStore.path_for(self.path)) if use_sqlite or sqlite_input else None
        fresh = self.store is not None and not sqlite_input and not self.store.path.exists()
        if self.store is not None and not fresh:
            self.path, self.fingerprint, self.document = self.store.load()
            from .visual_review_store import fingerprint
            current = fingerprint(self.path)
            if current is not None and current != self.fingerprint:
                raise ValueError(
                    f"The source JSON changed after this review workspace was created: {self.path}\n"
                    f"The workspace and its review edits remain in {self.store.path}. "
                    "Open a separate copy of the JSON to review the updated text."
                )
        else:
            raw = self.path.read_bytes()
            self.document = parse_json_bytes(raw)
            self.fingerprint = hashlib.sha256(raw).hexdigest()
        validate_visual(self.document)
        from .backend_registry import read_config
        from .visual_review_settings import apply_review_defaults
        self.document = apply_review_defaults(self.document, read_config(config_path))
        self.edit_timestamps = ReviewTimestampCache() if self.store is not None else None
        if fresh:
            self.document = self.edit_timestamps.normalize(self.document)
            validate_visual(self.document)
            self.store.create(self.path, self.fingerprint, self.document)
        if self.edit_timestamps is not None:
            self.edit_timestamps.seed(self.document)
        self.backup_path = self.path.with_name(self.path.stem + (
            ".review-backup.json.gz" if self.path.name.lower().endswith(".json.gz") else ".review-backup.json"))
        self.undo_stack = []
        self._history_entries = {}
        self.save_queue = None
        self.original_frames = {}
        from .visual_review_frames import resolve_review_directory
        self.review_directory = (Path(review_directory).expanduser().resolve() if review_directory else
                                 resolve_review_directory(self.document, self.path))
        self._sample_times = None

    def track(self, identifier):
        return next(t for t in self.document["tracks"] if t["id"] == identifier)

    def add_text_region(self, frame_name, box, rotation, scope):
        from .visual_manual import add_region
        working, previous, identifier = add_region(self.document, frame_name, box, rotation, scope)
        self.commit_frame_transfer(working, previous, propagate=False)
        return identifier

    def delete_text_region(self, identifier):
        track = self.track(identifier)
        if not track.get("manual_created"):
            raise ValueError("Only manually added elements can be deleted.")
        working = dict(self.document, tracks=[item for item in self.document["tracks"] if item["id"] != identifier])
        working.pop("frame_text_lengths", None)
        self.commit_frame_transfer(working, {identifier: copy.deepcopy(track)}, propagate=False)

    def languages(self):
        return list(dict.fromkeys(v for v in (self.document.get("source_language"),
                                             self.document.get("secondary_source_language")) if v))

    def merge_selected(self, identifiers, *, frame_name=None):
        from .visual_merge import merge_regions
        from .visual_merge_text import LocalMergeDictionary
        if not hasattr(self, "_merge_word_checker"):
            from .language_config import language_config_path
            config_path = self.save_queue.translations.config_path if self.save_queue else None
            self._merge_word_checker = LocalMergeDictionary(config_path, language_config_path(self.document))
        from .visual_timeline import frame_window
        frames = frame_index(self.document)
        selected = set(identifiers)
        frame = next((f for f in frames if f['name'] == frame_name), None) if frame_name else next(
            (f for f in frames if selected.issubset(f['track_ids'])), None)
        reveal_span = frame_window(self.document, frames, frame['name']) if frame else None
        working, previous, identifier = merge_regions(self.document, identifiers,
            word_checker=self._merge_word_checker, reveal_span=reveal_span)
        from .visual_manual import queue_merge_ocr
        if self.save_queue is not None:
            queue_merge_ocr(working, identifier, frame_document=self.document)
        from .visual_merge_cli import final_inclusion
        working = final_inclusion(working)
        self.commit_frame_transfer(working, previous, propagate=False)
        return identifier

    def split_element(self, identifier):
        from .visual_merge import split_region
        working, previous, identifiers = split_region(self.document, identifier)
        from .visual_merge_cli import final_inclusion
        working = final_inclusion(working)
        target = working.get("target_language")
        if target:
            import uuid
            for track in working["tracks"]:
                if (track["id"] not in identifiers or track.get("merge_hidden") or track.get("copy_backup")
                        or not track["text"].strip() or (track.get("translated_text") or "").strip()):
                    continue
                if track.get("language", working["source_language"]) == target:
                    track.update(translated_text=track["text"], translation_status="already-target-language")
                    track.pop("_translation_request", None)
                else:
                    if not track.get("_translation_request"):
                        track["_translation_request"] = uuid.uuid4().hex
                    track["translation_status"] = "needs-translation"
        self.commit_frame_transfer(working, previous, propagate=False)
        return identifiers

    def set_hidden_in_frame(self, identifier, name, hidden):
        from .visual_timeline import frame_window, merge_spans, stored_spans, subtract_spans
        frames = frame_index(self.document)
        frame = next((frame for frame in frames if frame["name"] == name), None)
        if frame is None or identifier not in frame["track_ids"]:
            raise ValueError("Select a frame containing this text before changing its visibility.")
        window = frame_window(self.document, frames, name)
        if window[1] <= window[0]:
            raise ValueError("This sample has no display interval.")
        previous = copy.deepcopy(self.track(identifier))
        spans = [(span["start"], span["end"]) for span in previous.get("hidden_spans", [])]
        spans = merge_spans([*spans, window]) if hidden else subtract_spans(spans, [window])
        working = dict(self.document, tracks=[copy.deepcopy(track) if track["id"] == identifier else track
                                             for track in self.document["tracks"]])
        working.pop("frame_text_lengths", None)
        track = next(track for track in working["tracks"] if track["id"] == identifier)
        if spans:
            track["hidden_spans"] = stored_spans(spans)
        else:
            track.pop("hidden_spans", None)
        if track == previous:
            return
        track.setdefault("review_history", []).append({
            "action": "hide-in-frame" if hidden else "show-in-frame", "frame": name,
            "start": window[0], "end": window[1], "time": datetime.now(timezone.utc).isoformat()})
        from .video_translation import validate_visual
        validate_visual(working)
        from .visual_frame_text import update_frame_text_lengths
        working = update_frame_text_lengths(working)
        self.commit_frame_transfer(working, {identifier: previous}, propagate=False)

    def hide_in_frames(self, identifiers, names):
        from .visual_rejection import prepare_hide
        working, previous = prepare_hide(self.document, identifiers, names)
        if previous:
            self.commit_frame_transfer(working, previous, propagate=False)
        return len(previous)

    def hide_element_in_frame_family(self, identifier, name):
        from .visual_frame_similarity import frame_parent_map
        _, parents = frame_parent_map(self.document)
        names = [name, *parents.get(name, [])]
        pairs = self.propagate_parent_edits([identifier], frame_names=[name], pairs_only=True)
        return self.hide_in_frames([identifier, *pairs], names)

    def unhide_in_frames(self, identifiers, names):
        from .visual_rejection import prepare_hide
        working, previous = prepare_hide(self.document, identifiers, names, hidden=False)
        if previous:
            self.commit_frame_transfer(working, previous, propagate=False)
        return len(previous)

    def _commit(self, *, action=None):
        if self.store is not None:
            self.document = self.edit_timestamps.normalize(self.document)
            self.edit_timestamps.seed(self.document)
            if self.save_queue is None:
                self.store.save(self.document, action=action)
                return
        if self.save_queue is not None:
            if action is None:
                self.save_queue.submit(self.document)
            else:
                self.save_queue.submit(self.document, action=action)
            return
        from .video_translation import parse_json_bytes, save_json, stage_json
        from .synthesis import publish

        raw = self.path.read_bytes()
        if hashlib.sha256(raw).hexdigest() != self.fingerprint:
            raise ValueError("The JSON changed outside this window. Reopen it before saving; your external changes were preserved.")
        if not self.backup_path.exists():
            save_json(self.backup_path, parse_json_bytes(raw), False)
        temporary = stage_json(self.path,self.document)
        try:
            fingerprint = hashlib.sha256(temporary.read_bytes()).hexdigest()
            if hashlib.sha256(self.path.read_bytes()).hexdigest() != self.fingerprint:
                raise ValueError("The JSON changed outside this window. Reopen it before saving; your external changes were preserved.")
            publish(temporary,self.path,True)
            self.fingerprint = fingerprint
        finally:
            temporary.unlink(missing_ok=True)

    def _commit_edit(self, undo):
        if getattr(self, "store", None) is None:
            self._commit()
            self.undo_stack.append(undo)
            return
        from uuid import uuid4
        from .visual_review_store import HISTORY_LIMIT

        # Keep lightweight action identities for selection and transfer dialogs.
        # SQLite owns the actual before and after records.
        token = uuid4().hex
        preferred = next((key for key, _ in undo if not key.startswith("__visual_review_")), None)
        self._commit(action=(token, preferred))
        entry = ReviewAction(undo)
        self._history_entries = {key: saved for key, saved in self._history_entries.items() if saved.applied}
        self._history_entries[token] = entry
        self.undo_stack.append(entry)
        if len(self._history_entries) > HISTORY_LIMIT:
            oldest = self._history_entries.pop(next(iter(self._history_entries)))
            self.undo_stack[:] = [saved for saved in self.undo_stack if saved is not oldest]

    def _begin_edit(self, identifiers=()):
        """Queued snapshots stay immutable; copy only tracks touched by this edit."""
        if self.save_queue is not None or self.store is not None:
            identifiers = set(identifiers)
            self.document = dict(self.document, tracks=[copy.deepcopy(t) if t["id"] in identifiers else t
                                                       for t in self.document["tracks"]])
            if identifiers:
                self.document.pop("frame_text_lengths", None)

    def propagate_parent_edits(self, identifiers, *, frame_names=None, pairs_only=False, inventory=None):
        """Copy changed parent regions into their paired child regions."""
        from .visual_frame_similarity import frame_parent_map
        from .visual_transfer import (LAYOUT_FIELDS, TEXT_FIELDS, frame_regions,
                                      frames_for_transfer, transfer_plan,
                                      child_track_matching_settings, family_propagation_settings,
                                      frame_chain_branches, sampled_region_geometry)

        identifiers = set(identifiers)
        if not identifiers:
            return []
        _, parents = frame_parent_map(self.document)
        if not parents:
            return []
        tracks_by_id = {track["id"]: track for track in self.document["tracks"]}
        parent_names = set(parents)
        parent_timestamps = {}
        for frame in self.document.get("frame_ocr", {}).get("frames", []):
            image = frame.get("image")
            name = (str(image).replace("\\", "/").rsplit("/", 1)[-1] if image else
                    frame.get("id", "") + ".jpg")
            if name in parent_names:
                parent_timestamps[frame.get("timestamp")] = name
        candidate_parents = set(frame_names or ())
        for identifier in identifiers if frame_names is None else ():
            track = tracks_by_id.get(identifier)
            if track is None:
                continue
            review_frame = track.get("review_frame", {})
            image = review_frame.get("image")
            if image:
                name = str(image).replace("\\", "/").rsplit("/", 1)[-1]
                if name in parent_names:
                    candidate_parents.add(name)
            for observation in track.get("observations", []):
                name = parent_timestamps.get(observation.get("timestamp"))
                if name:
                    candidate_parents.add(name)
        if not candidate_parents:
            return []
        relevant_names = {name for parent in candidate_parents for name in (parent, *parents.get(parent, []))}
        frames = {frame["name"]: frame for frame in frames_for_transfer(
            self.document, names=relevant_names, inventory=inventory)}
        pairs = {}
        matching = child_track_matching_settings(self.document)
        size = (self.document["source"]["width"], self.document["source"]["height"])
        for parent_name, child_names in parents.items():
            if parent_name not in candidate_parents:
                continue
            parent = frames.get(parent_name)
            if parent is None:
                continue
            source_regions = [region for region in frame_regions(self.document, parent, tracks_by_id=tracks_by_id, detached=False)
                              if not region.get("manual_created")]
            sources = [region for region in source_regions if region["id"] in identifiers]
            if not sources:
                continue
            similarity = family_propagation_settings(self.document, parent_name)
            dynamic = similarity["family_builder"] == "dynamic"
            children = [frames[name] for name in child_names if name in frames]
            branches = frame_chain_branches(parent, children) if dynamic else [children]
            for branch in branches:
                reference_regions = sampled_region_geometry(source_regions, parent) if dynamic else source_regions
                roots = {region["id"]: region["id"] for region in sources}
                for destination in branch:
                    if dynamic and abs(destination["timestamp"] - parent["timestamp"]) > similarity["lookahead_seconds"]:
                        break
                    target_regions = [region for region in frame_regions(self.document, destination, tracks_by_id=tracks_by_id, detached=False)
                                      if not region.get("manual_created")]
                    if dynamic:
                        target_regions = sampled_region_geometry(target_regions, destination)
                    # Match sampled child geometry before copying parent layout.
                    plan = transfer_plan(reference_regions, target_regions, "matched_keep", matching, size)
                    next_roots = {}
                    for source_index, target_index in plan["pairs"]:
                        source, target = reference_regions[source_index], target_regions[target_index]
                        root = roots.get(source["id"])
                        if root is not None:
                            if target["id"] != root:
                                pairs.setdefault(target["id"], root)
                            next_roots[target["id"]] = root
                    if dynamic:
                        if not next_roots:
                            break
                        reference_regions, roots = target_regions, next_roots
        if pairs_only:
            return pairs
        if not pairs:
            return []
        previous = [(identifier, copy.deepcopy(tracks_by_id[identifier])) for identifier in pairs]
        # Keep the original document intact for an atomic family/track rollback,
        # including sessions that save synchronously.
        self.document = dict(self.document, tracks=[copy.deepcopy(track) if track["id"] in pairs else track
                                                    for track in self.document["tracks"]])
        self.document.pop("frame_text_lengths", None)
        tracks_by_id = {track["id"]: track for track in self.document["tracks"]}
        before_by_id = dict(previous)
        timestamp = datetime.now(timezone.utc).isoformat()
        for target_id, source_id in pairs.items():
            source, target = tracks_by_id[source_id], tracks_by_id[target_id]
            before = before_by_id[target_id]
            for field in TEXT_FIELDS + LAYOUT_FIELDS:
                if field == "style":
                    continue  # The child's sampled colors belong to its own picture.
                if field in source:
                    target[field] = copy.deepcopy(source[field])
                else:
                    target.pop(field, None)
            target.pop("dictionary_review", None)
            target.pop("translation_dictionary_review", None)
            target["sample_background"] = True
            target.setdefault("review_history", []).append({
                "action": "similar-frame-parent-sync", "time": timestamp,
                "source_track_id": source_id, "previous_text": before.get("text"),
                "text": target.get("text")})
        return previous

    def update_similar_frame_groups(self, groups, *, sync_parent=None, regroup_settings=None):
        working, undo = self.prepare_similar_frame_groups(
            self.document, groups, sync_parent=sync_parent, regroup_settings=regroup_settings)
        self.commit_family_update(working, undo)

    @staticmethod
    def prepare_similar_frame_groups(original, groups, *, sync_parent=None, regroup_settings=None, inventory=None):
        """Prepare family metadata and propagation without persistence or Tk access."""
        previous = copy.deepcopy(original.get("processing", {}))
        prepared = ReviewSession.__new__(ReviewSession)
        prepared.document = dict(original, processing=copy.deepcopy(previous))
        review = prepared.document["processing"].setdefault("visual_review", {})
        if regroup_settings is not None:
            review["regroup_settings"] = copy.deepcopy(regroup_settings)
        if groups:
            review["similar_frame_groups"] = copy.deepcopy(groups)
        else:
            review.pop("similar_frame_groups", None)
        propagated = []
        if sync_parent is not None:
            from .video_translation import validate_visual
            if inventory is None:
                inventory = frame_index(prepared.document)
            parent = next(frame for frame in inventory if frame["name"] == sync_parent)
            propagated = prepared.propagate_parent_edits(parent["track_ids"], frame_names={sync_parent},
                                                          inventory=inventory)
            validate_visual(prepared.document)
        return prepared.document, [("__visual_review_processing__", previous), *propagated]

    def commit_family_update(self, working, undo):
        original = self.document
        self.document = working
        try:
            self._commit_edit(undo)
        except BaseException:
            self.document = original
            raise

    def set_frame_parent(self, frame_name):
        groups = copy.deepcopy(self.document.get("processing", {}).get("visual_review", {}).get("similar_frame_groups", []))
        changed = False
        for group in groups:
            if frame_name in group.get("child_frames", []):
                old_parent = group["parent_frame"]
                group["child_frames"] = [name for name in group["child_frames"] if name != frame_name]
                group["child_frames"].append(old_parent)
                group["parent_frame"] = frame_name
                group["family_id"] = frame_name
                changed = True
                break
        if changed:
            self.update_similar_frame_groups(groups)
        return changed

    def declare_frame_children(self, parent_name, child_names):
        """Reassign frames and synchronize matched child tracks in one edit."""
        working, undo, count = self.prepare_frame_children(self.document, parent_name, child_names)
        self.commit_family_update(working, undo)
        return count

    @staticmethod
    def prepare_frame_children(document, parent_name, child_names):
        from .visual_frame_similarity import frame_parent_map

        selected = list(dict.fromkeys(name for name in child_names if name != parent_name))
        if not selected:
            raise ValueError("Select at least one child frame other than the chosen parent.")
        inventory = frame_index(document)
        available = {frame["name"] for frame in inventory}
        if {parent_name, *selected} - available:
            raise ValueError("A selected frame is no longer available. Start family selection again.")
        _, parents = frame_parent_map(document)
        # Include the destination's existing children and flatten any selected
        # parent families. The seen set prevents self-parenting and duplicates.
        members = [parent_name, *selected]
        seen = set(members)
        for name in members:
            for child in parents.get(name, []):
                if child not in seen:
                    seen.add(child)
                    members.append(child)
        children = members[1:]
        original = document.get("processing", {}).get("visual_review", {}).get("similar_frame_groups", [])
        groups = []
        destination = {}
        for saved in original:
            group = copy.deepcopy(saved)
            name = group["parent_frame"]
            if name == parent_name:
                destination = group
            if name in seen:
                continue
            remaining = [child for child in group["child_frames"] if child not in seen]
            if not remaining:
                continue
            if remaining != group["child_frames"]:
                group["child_frames"] = remaining
                group["similar_frames"] = [name, *remaining]
            groups.append(group)
        destination.update(parent_frame=parent_name, family_id=parent_name,
                           child_frames=children, similar_frames=[parent_name, *children])
        groups.append(destination)
        working, undo = ReviewSession.prepare_similar_frame_groups(
            document, groups, sync_parent=parent_name, inventory=inventory)
        return working, undo, len(children)

    def release_frame_from_parent(self, frame_name):
        return bool(self.release_frames_from_parent([frame_name]))

    def release_frames_from_parent(self, frame_names):
        """Detach selected children across families with one save and undo entry."""
        frame_names = set(frame_names)
        groups = copy.deepcopy(self.document.get("processing", {}).get("visual_review", {}).get("similar_frame_groups", []))
        released = set()
        former_parents = {}
        kept = []
        for group in groups:
            children = group.get("child_frames", [])
            detached = frame_names.intersection(children)
            if detached:
                former_parents.update({name: group["parent_frame"] for name in detached})
                group["child_frames"] = [name for name in children if name not in detached]
                group["similar_frames"] = [name for name in group.get("similar_frames", []) if name not in detached]
                released.update(detached)
            if group.get("child_frames"):
                kept.append(group)
        if released:
            working, undo = self.prepare_similar_frame_groups(self.document, kept)
            working["processing"]["visual_review"].setdefault("former_parents", {}).update(former_parents)
            self.commit_family_update(working, undo)
        return len(released)

    def release_all_frame_children(self, frame_name):
        from .visual_frame_similarity import frame_parent_map
        return bool(self.release_frames_from_parent(frame_parent_map(self.document)[1].get(frame_name, [])))

    def unlink_parent_text(self, frame_names):
        from .visual_parent_unlink import prepare_unlink_parent_text
        working, previous = prepare_unlink_parent_text(self.document, frame_names)
        return self.commit_frame_transfer(working, previous, propagate=False)

    def enable_background_saves(self, assessor=None, config_path=None, auto_install=False, translation_threads=1):
        from .visual_review_save import ReviewSaveQueue
        self.save_queue = ReviewSaveQueue(self, assessor, config_path, auto_install, translation_threads)

    def merge_dictionary_results(self, saved):
        """Merge evidence without reverting edits queued after this snapshot."""
        evidence = {t["id"]: t for t in saved["tracks"]}
        updated = []
        changed = set()
        for current in self.document["tracks"]:
            original = current
            previous = evidence.get(current["id"])
            track = current
            if previous is not None:
                ocr_request = current.get("_manual_ocr_request")
                if (ocr_request and ocr_request == previous.get("last_manual_ocr_request")
                        and not current["text"]):
                    # OCR owns recognition results, not current merge membership,
                    # geometry or display windows. A completed older snapshot must
                    # never resurrect a constituent hidden by a newer merge.
                    track = dict(current)
                    for key in ("text", "raw_text", "confidence", "line_count", "lines", "style",
                                "language", "language_evidence", "last_manual_ocr_request", "manual_ocr_error",
                                "review_reasons", "_translation_request", "translated_text", "translation_model_text",
                                "automatic_discard",
                                "translation_status", "translation_outdated", "review_translation_error",
                                "last_review_translation_request", "translation_dictionary_review"):
                        if key in previous:
                            track[key] = previous[key]
                        else:
                            track.pop(key, None)
                    track.pop("_manual_ocr_request", None)
                    track.pop('_merge_ocr_fallback', None)
                    track.pop('_merge_ocr_translate', None)
                    history = current.get("review_history", [])
                    completed_history = [record for record in previous.get("review_history", [])
                                         if record.get("request") == ocr_request and record not in history]
                    if completed_history:
                        track["review_history"] = [*history, *completed_history]
                    chosen = current.get("language", self.document["source_language"])
                    if chosen != self.document["source_language"] and chosen != track.get("language"):
                        track["language"] = chosen
                        track["language_evidence"] = dict(track.get("language_evidence", {}),
                                                          selected=chosen, reason="manual-selection")
                        for key in ("translated_text", "translation_model_text", "review_translation_error",
                                    "last_review_translation_request", "translation_dictionary_review"):
                            track.pop(key, None)
                        if self.document.get("target_language"):
                            track["_translation_request"] = ocr_request
                            track["translation_status"] = "needs-translation"
                    # Retain decisions made while OCR was running.
                    for key in ("enabled", "reviewed", "done", "review_status", "hidden_spans"):
                        if key in current and (current.get("reviewed") or key == "hidden_spans" or not previous.get("automatic_discard")):
                            track[key] = current[key]
                        elif key in previous and previous.get("automatic_discard"):
                            track[key] = previous[key]
                    current = track
                request = current.get("_translation_request")
                if (request and request == previous.get("last_review_translation_request")
                        and current["text"] == previous["text"]
                        and current.get("language") == previous.get("language")):
                    track = dict(current)
                    for key in ("translated_text", "translation_model_text", "translation_status", "translation_outdated",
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
                       ("text", "translated_text", "language", "reviewed", "enabled", "review_status", "done")):
                    if track is current:
                        track = dict(current)
                    track["review_reasons"] = previous["review_reasons"]
            if track != original:
                changed.add(track["id"])
            else:
                track = original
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
        return changed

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
        if self.track(identifier).get('_manual_ocr_request'):
            return  # Recognition queues translation after reading the combined crop.
        if not source.strip() or language not in self.languages():
            raise ValueError("Enter nonempty source text and choose a declared source language.")
        previous = copy.deepcopy(self.track(identifier))
        self._begin_edit([identifier])
        track = self.track(identifier)
        propagated = []
        try:
            track.update(text=source.strip(), language=language)
            track.pop("_manual_ocr_request", None)
            track.pop("dictionary_review", None)
            self._request_translation(track)
            propagated = self.propagate_parent_edits([identifier])
            self._commit_edit([(identifier, previous), *propagated])
        except BaseException:
            for track_id, saved in [(identifier, previous), *propagated]:
                track = self.track(track_id)
                track.clear()
                track.update(saved)
            raise

    def save_review_thresholds(self, values, child_matching=None, target_font=None, merge_overlap=None, merge_text=None,
                               auto_translate_after_merge=None, ocr_include=..., ocr_include_stage=None):
        from .visual_review_settings import validate_thresholds, apply_ocr_threshold, review_thresholds
        if child_matching is not None:
            from .visual_transfer import validate_region_matching
            child_matching = validate_region_matching(child_matching)
        values = {**review_thresholds(self.document), **validate_thresholds(values)}
        if ocr_include is not ...:
            from .visual_text import ocr_include_argument
            ocr_include = ocr_include_argument(ocr_include)
        if ocr_include_stage is not None:
            from .visual_text import ocr_include_stage as validate_include_stage
            ocr_include_stage = validate_include_stage(ocr_include_stage)
        if target_font is not None:
            from .visual_review_settings import validate_target_font
            target_font = validate_target_font(target_font, config_path=getattr(self, "config_path", None))
        if merge_overlap is not None:
            from .visual_review_settings import validate_merge_overlap
            merge_overlap = validate_merge_overlap(merge_overlap)
        if merge_text is not None:
            from .visual_review_settings import validate_merge_text
            merge_text = validate_merge_text(merge_text)
        if auto_translate_after_merge is not None and type(auto_translate_after_merge) is not bool:
            raise ValueError("Auto translate after merge must be true or false.")
        original = self.document
        self.document = dict(original, processing=copy.deepcopy(original.get("processing", {})))
        self.document["processing"].setdefault("visual_review", {})["thresholds"] = values
        if target_font is not None:
            self.document["processing"]["visual_review"]["target_font"] = target_font
        if merge_overlap is not None:
            self.document["processing"]["visual_review"]["merge_overlap"] = merge_overlap
        if merge_text is not None:
            self.document["processing"]["visual_review"]["merge_text"] = merge_text
        if auto_translate_after_merge is not None:
            self.document["processing"]["visual_review"]["auto_translate_after_merge"] = auto_translate_after_merge
        if child_matching is not None:
            self.document["processing"]["visual_review"]["child_track_matching"] = child_matching
        if ocr_include_stage is not None:
            self.document["processing"]["ocr_include_stage"] = ocr_include_stage
        if ocr_include is not ... or ocr_include_stage is not None:
            from .visual_ocr_include import reassess_ocr_include
            if ocr_include is not ...:
                self.document["processing"]["ocr_include"] = ocr_include
            self.document = reassess_ocr_include(self.document,
                final_only=self.document["processing"].get("ocr_include_stage", "single") == "merged")
        self.document = apply_ocr_threshold(self.document, values)
        try:
            if getattr(self, "store", None) is not None:
                self._commit_edit([("__visual_review_processing__", original.get("processing", {}))])
            else:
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
        propagated = []
        try:
            track.update(text=source_text.strip(),language=language,translated_text=translated_text.strip(),translation_status="translated")
            track.pop("_manual_ocr_request", None)
            track.pop('translation_model_text', None)
            if provenance.get('translation_model_text') and provenance['translation_model_text'] != track['translated_text']:
                track['translation_model_text'] = provenance['translation_model_text']
            track.pop("translation_outdated", None)
            track.setdefault("review_history",[]).append({"action":"retranslate","time":datetime.now(timezone.utc).isoformat(),
                "previous_text":previous["text"],"previous_translation":previous.get("translated_text"),
                "text":track["text"],"translated_text":track["translated_text"],"settings":provenance})
            propagated = self.propagate_parent_edits([identifier])
            self._commit_edit([(identifier, previous), *propagated])
        except BaseException:
            for track_id, saved in [(identifier, previous), *propagated]:
                track = self.track(track_id)
                track.clear()
                track.update(saved)
            raise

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

    def save_transfer_search(self, values, matching=None, hide_children=None, mode=None):
        from .visual_transfer import MODES,validate_similarity_settings,validate_region_matching
        values = validate_similarity_settings(values)
        if mode is not None and (not isinstance(mode, str) or mode not in MODES):
            raise ValueError("Choose a valid frame copy mode.")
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
        if mode is not None:
            settings["frame_transfer_mode"] = mode
        if hide_children is not None:
            if type(hide_children) is not bool:
                self.document["processing"] = previous
                raise ValueError("Hide children must be true or false.")
            settings["frame_transfer_hide_children"] = hide_children
        try:
            self._commit()
        except BaseException:
            self.document["processing"] = previous
            raise

    def save_transfer_mode(self, mode):
        from .visual_transfer import MODES
        if not isinstance(mode, str) or mode not in MODES:
            raise ValueError("Choose a valid frame copy mode.")
        previous = self.document.get("processing", {})
        if previous.get("visual_review", {}).get("frame_transfer_mode") == mode:
            return
        original = self.document
        self.document = dict(original, processing=copy.deepcopy(previous))
        self.document["processing"].setdefault("visual_review", {})["frame_transfer_mode"] = mode
        try:
            self._commit()
        except BaseException:
            self.document = original
            raise

    def save_view_settings(self, *, show_final_text, hide_children, show_details=None, render_language=None, labelled=None,
                           framed=None):
        values = dict(show_final_text=show_final_text, hide_children=hide_children)
        if show_details is not None:
            values["show_details"] = show_details
        if labelled is not None:
            values["labelled"] = labelled
        if framed is not None:
            values["framed"] = framed
        if any(type(value) is not bool for value in values.values()):
            raise ValueError("Review view settings must be true or false.")
        if render_language is not None:
            if render_language not in preview_languages(self.document):
                raise ValueError("Render language must be one of this JSON's source or target languages.")
            values["render_language"] = render_language
        original = self.document
        review = original.get("processing", {}).get("visual_review", {})
        if all(review.get(key) == value for key, value in values.items()):
            return
        self.document = dict(original, processing=copy.deepcopy(original.get("processing", {})))
        self.document["processing"].setdefault("visual_review", {}).update(values)
        try:
            self._commit()
        except BaseException:
            self.document = original
            raise

    def save_transfer_hide_children(self, value):
        if type(value) is not bool:
            raise ValueError("Hide children must be true or false.")
        previous = copy.deepcopy(self.document.get("processing", {}))
        self._begin_edit()
        self.document["processing"] = copy.deepcopy(previous)
        settings = self.document.setdefault("processing", {}).setdefault("visual_review", {})
        settings["frame_transfer_hide_children"] = value
        try:
            self._commit()
        except BaseException:
            self.document["processing"] = previous
            raise

    def save_video_preview_settings(self, values):
        from .visual_video_preview import validate_preview_settings

        validate_preview_settings(self.document, values)
        original = self.document
        if original.get("processing", {}).get("visual_review", {}).get("video_preview") == values:
            return
        self.document = dict(original, processing=copy.deepcopy(original.get("processing", {})))
        self.document["processing"].setdefault("visual_review", {})["video_preview"] = dict(values)
        try:
            self._commit()
        except BaseException:
            self.document = original
            raise

    def transfer_frames(self, sources, frames, mode, allow_ambiguous=False, matching=None, *, direct=False,
                        complete_review=False):
        # Explicit family copies use one frozen source for every member, without
        # dynamic lookahead/chaining or a second parent-propagation pass.
        working, previous = self.prepare_frame_transfer(self.document, sources, frames, mode, allow_ambiguous, matching,
                                                       direct=direct, complete_review=complete_review)
        return self.commit_frame_transfer(working, previous, propagate=not (direct or complete_review or mode == "replace_layout"))

    @staticmethod
    def prepare_frame_transfer(original, sources, frames, mode, allow_ambiguous=False, matching=None, *, direct=False,
                               complete_review=False):
        """Build and validate a detached transaction without touching GUI/session state."""
        if mode == "replace_layout":
            from .visual_timeline import prepare_hard_copy
            return prepare_hard_copy(original, sources, frames, complete_review=True)
        if complete_review:
            raise ValueError("Completing frame review requires the full 1:1 transfer mode.")
        from .visual_transfer import (apply_transfer, frame_similarity_settings, frame_regions,
                                      frame_chain_branches, frames_for_transfer, sampled_region_geometry)
        from .video_translation import validate_visual
        working = dict(original, tracks=copy.deepcopy(original["tracks"]))
        working.pop("frame_text_lengths", None)
        previous = {}
        settings = frame_similarity_settings(original)
        dynamic = settings["family_builder"] == "dynamic" and not (direct or complete_review)
        source_ids = {region["id"] for region in sources}
        source_name = next((region.get("match_frame_name") for region in sources
                            if region.get("match_frame_name")), None)
        origin = next((frame for frame in frames_for_transfer(original)
                       if (frame["name"] == source_name if source_name else
                           set(frame["track_ids"]) == source_ids)), None) if dynamic else None
        if dynamic and origin is None:
            raise ValueError("The source frame changed. Reopen the copy dialog.")
        branches = frame_chain_branches(origin, frames) if dynamic else [frames]
        for branch in branches:
            reference_sources = sources
            reference_geometry = sources
            for frame in branch:
                if dynamic and abs(frame["timestamp"] - origin["timestamp"]) > settings["lookahead_seconds"]:
                    break
                changes, _ = apply_transfer(working, reference_sources, frame, mode, allow_ambiguous, matching,
                                            reference_regions=reference_geometry if dynamic else None)
                for identifier, saved in changes:
                    if identifier not in previous:
                        previous[identifier] = saved
                if dynamic:
                    reference_sources = frame_regions(working, frame)
                    reference_geometry = sampled_region_geometry(frame_regions(original, frame), frame)
        if previous:
            validate_visual(working)
        return working, previous

    def commit_frame_transfer(self, working, previous, *, propagate=True):
        if not previous:
            return 0
        original = self.document
        self.document = working
        try:
            if propagate:
                propagated = self.propagate_parent_edits(previous)
                previous.update(propagated)
            self.queue_revealed_translations(previous)
            self._commit_edit(list(previous.items()))
        except BaseException:
            self.document = original
            raise
        return len(previous)

    def queue_revealed_translations(self, previous):
        """Translate newly visible text once, retaining existing target wording."""
        from .visual_timeline import display_spans, subtract_spans
        import uuid

        target = self.document.get('target_language')
        if not target:
            return
        for track in self.document['tracks']:
            before = previous.get(track['id'])
            if (not before or not track.get('enabled', True) or not track['text'].strip()
                    or (track.get('translated_text') or '').strip()
                    or track.get('_translation_request') or track.get('_manual_ocr_request')):
                continue
            if not subtract_spans(display_spans(track), display_spans(before)):
                continue
            if track.get('language', self.document['source_language']) == target:
                track.update(translated_text=track['text'], translation_status='already-target-language')
            else:
                track['_translation_request'] = uuid.uuid4().hex
                track['translation_status'] = 'needs-translation'

    def decide_editors(self, identifier, action, source, translation, language, auto_translate=False,
                       translation_edited=None, translation_provenance=None, preserve_rejection=False):
        """Save both editor values in one publication and one undo entry."""
        previous = copy.deepcopy(self.track(identifier))
        preserve_rejection = preserve_rejection and not previous.get("enabled", True) and action == "accepted"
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
            self._apply_decision(identifier, action, source, "text", language, preserve_decision=preserve_rejection)
            if action == "accepted" and translated:
                if translation.strip() and (target_changed or not source_changed):
                    self._apply_decision(identifier, action, translation, "translated_text", preserve_decision=preserve_rejection)
                    track = self.track(identifier)
                    if translation_provenance and isinstance(translation_provenance.get('translation_model_text'), str):
                        track['translation_model_text'] = translation_provenance['translation_model_text']
                    track["translation_status"] = "reviewed"
                    track.pop("translation_outdated", None)
                elif auto_translate and not preserve_rejection:
                    self._request_translation(self.track(identifier))
            propagated = self.propagate_parent_edits([identifier])
            self._commit_edit([(identifier, previous), *propagated])
        except BaseException:
            for track_id, saved in [(identifier, previous), *locals().get("propagated", [])]:
                track = self.track(track_id)
                track.clear()
                track.update(saved)
            raise

    def decide_many(self, identifiers, action, field="text", edits=None, auto_translate=False, propagate=True):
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
            propagated = self.propagate_parent_edits(identifiers) if propagate else []
            # A frame rejection may explicitly include both a parent and its
            # children. Undo must retain their state before the whole batch.
            original_ids = set(identifiers)
            propagated = [(identifier, saved) for identifier, saved in propagated if identifier not in original_ids]
            self._commit_edit([*previous, *propagated])
        except BaseException:
            for identifier, saved in [*previous, *locals().get("propagated", [])]:
                track = self.track(identifier)
                track.clear()
                track.update(saved)
            raise

    def _apply_decision(self, identifier, action, text=None, field="text", language=None, *, preserve_decision=False):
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
                    track.pop("_manual_ocr_request", None)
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
            if not preserve_decision:
                track.pop('auto_rejection_review', None)
                track["enabled"] = action != "rejected"
                track["reviewed"] = True
                track["review_status"] = action
                track["done"] = True
                track["review_reasons"] = []
                track.pop("unclear", None)
            track.setdefault("review_history", []).append({
                "action": "edited" if preserve_decision else action, "field": field, "time": datetime.now(timezone.utc).isoformat(),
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

    def _move_history(self, *, redo=False):
        move = self.save_queue.move_history if self.save_queue else self.store.move_history
        result = move(redo=redo)
        if result is None:
            return None
        (token, preferred), self.document = result
        self.edit_timestamps.seed(self.document)
        entry = self._history_entries.get(token)
        if entry is not None:
            entry.applied = redo
            if redo:
                self.undo_stack.append(entry)
            else:
                self.undo_stack[:] = [saved for saved in self.undo_stack if saved is not entry]
        return preferred or "__visual_review_processing__"

    def redo(self):
        if self.store is not None:
            return self._move_history(redo=True)
        return None

    def undo(self):
        if getattr(self, "store", None) is not None:
            return self._move_history()
        if not self.undo_stack:
            return None
        previous = self.undo_stack[-1]
        if previous[0][0] == "__visual_review_rerun__":
            original = self.document
            self.document = copy.deepcopy(previous[0][1])
            current_view = original.get("processing", {}).get("visual_review", {})
            for key in ("show_final_text", "hide_children", "show_details", "render_language", "labelled", "framed", "video_preview"):
                if key in current_view:
                    self.document["processing"].setdefault("visual_review", {})[key] = current_view[key]
            try:
                self._commit()
            except BaseException:
                self.document = original
                raise
            self.undo_stack.pop()
            return previous[0][0]
        original = self.document
        current = copy.deepcopy(self.document["tracks"]) if self.save_queue is None else None
        track_entries = [(identifier, saved) for identifier, saved in previous
                         if identifier != "__visual_review_processing__"]
        tracks_by_id = {track["id"]: track for track in self.document["tracks"]}
        visibility_changed = any("hidden_spans" in tracks_by_id.get(identifier, {}) or (saved and "hidden_spans" in saved)
                                 for identifier, saved in track_entries)
        harmonization_changed = any(tracks_by_id.get(identifier, {}).get("harmonization") or
                                    tracks_by_id.get(identifier, {}).get("geometry_stabilization") or
                                    tracks_by_id.get(identifier, {}).get("harmonized_into")
                                    for identifier, _ in track_entries)
        metadata_entry = next((saved for identifier, saved in previous
                               if identifier == "__visual_review_processing__"), None)
        self._begin_edit(identifier for identifier, _ in track_entries)
        if metadata_entry is not None:
            self.document = dict(self.document, processing=copy.deepcopy(metadata_entry))
            # Undo decisions/families without reverting a more recent view choice.
            current_view = original.get("processing", {}).get("visual_review", {})
            for key in ("show_final_text", "hide_children", "show_details", "render_language", "labelled", "framed",
                        "video_preview"):
                if key in current_view:
                    self.document["processing"].setdefault("visual_review", {})[key] = current_view[key]
        for identifier, saved in track_entries:
            if saved is None:
                self.document["tracks"] = [track for track in self.document["tracks"] if track["id"] != identifier]
            else:
                track = next((item for item in self.document["tracks"] if item["id"] == identifier), None)
                if track is None:
                    self.document["tracks"].append(copy.deepcopy(saved))
                else:
                    track.clear()
                    track.update(saved)
        self.document.pop("frame_text_lengths", None)
        if visibility_changed or harmonization_changed or any(saved and (saved.get("merged_from") or "merge_hidden" in saved) for _, saved in track_entries):
            from .visual_frame_text import update_frame_text_lengths
            self.document = update_frame_text_lengths(self.document)
        try:
            self._commit()
        except BaseException:
            if self.save_queue is None:
                self.document = original
                self.document["tracks"] = current
            else:
                self.document = original
            raise
        self.undo_stack.pop()
        return previous[0][0]

    def image_paths(self, track):
        from .visual_review_frames import review_frame_mode
        def resolve(value, fallback):
            if value:
                path = self.review_directory / value
                if path.is_file():
                    return path
            return fallback if fallback.is_file() else None

        crop = resolve(track.get("review_crop"), self.review_directory/f"{track['id']}.png")
        context = (resolve(track["review_image"], self.review_directory/"missing-context")
                   if review_frame_mode(self.document) == "all" and track.get("review_image") else None)
        if (context is None and crop is not None and "review_image" not in track and
                "ocr_save_review_frames" not in self.document.get("processing", {})):
            # Older documents lack explicit image references. The crop is saved
            # just before its annotated frame, so use the first subsequent image.
            if self._sample_times is None:
                samples = sorted((p.stat().st_mtime_ns, str(p))
                                 for pattern in ("f-*.jpg", "sample-*.jpg")
                                 for p in self.review_directory.glob(pattern))
                self._sample_times = samples
            index = bisect_left(self._sample_times, (crop.stat().st_mtime_ns, ""))
            if index < len(self._sample_times):
                context = Path(self._sample_times[index][1])
        return crop, context


_review_window_position = None


class ReviewWindow:
    def __init__(self, root, path=None, review_directory=None, field=None, config_path=None, auto_install=False,
                 dictionary_check=False, async_saves=False, async_loading=False, translation_threads=1,
                 use_sqlite=False):
        import tkinter as tk
        from tkinter import ttk

        self.root, self.session, self.identifier = root, None, None
        from .visual_auto_merge import AutoMergeController
        self.auto_merge = AutoMergeController(self)
        self._review_backup_paths = set()
        self._frame_browser = None
        self.config_path,self.auto_install = config_path,auto_install is True
        self.translation_threads = translation_threads
        from .backend_registry import read_config
        self.review_config = read_config(config_path)
        self.dictionary_check = dictionary_check
        self.async_saves = async_saves or dictionary_check
        self._dictionary_auto_install = auto_install
        self._save_poll = None
        self._opening_check = False
        self.async_loading = async_loading
        self.use_sqlite = use_sqlite
        self._loading_document = False
        self._load_poll = None
        self._load_generation = 0
        self._spinning = False
        self._after_saves = None
        self._save_message = ""
        self._sessions = []
        self._translation_busy,self._translation_job = False,None
        self._copy_text_source = None
        self._retranslation_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="visual-retranslate")
        self._retranslation_future = None
        self.review_directory, self.initial_field = review_directory, field
        self._loading = False
        self._images = []
        self.sort_column, self.sort_reverse = "#0", False
        self._tooltip = None
        root.title("Video text review")
        geometry = f"{min(1560, max(960, root.winfo_screenwidth()-80))}x{min(850, max(680, root.winfo_screenheight()-100))}"
        if _review_window_position is not None:
            geometry += f"{_review_window_position[0]:+d}{_review_window_position[1]:+d}"
        root.geometry(geometry)
        root.minsize(960, 680)
        root.columnconfigure(0, weight=1)
        root.rowconfigure(1, weight=1)
        header = ttk.Frame(root, padding=10)
        header.grid(row=0, column=0, sticky="ew")
        ttk.Button(header, text="Open visual JSON…", command=self.open_file).pack(side="left")
        ttk.Button(header, text="Review frames…", command=self.open_frames).pack(side="left", padx=6)
        self.path_label = SelectableLabel(header, text="Open a completed OCR or translated visual JSON")
        self.path_label.pack(side="left", padx=12)
        self.save_status = tk.StringVar(value="Saved")
        self.save_label = SelectableLabel(header, textvariable=self.save_status)
        self.save_label.pack(side="right", padx=8)
        self.spinner = ttk.Progressbar(header, mode="indeterminate", length=45)
        self.retry_save_button = ttk.Button(header, text="Retry save", command=self.retry_save)
        self.save_copy_button = ttk.Button(header, text="Save copy…", command=self.save_copy)
        self.settings_button = ttk.Button(header, text="✿", width=3, command=self.open_thresholds)
        self.settings_button.pack(side="right", padx=4)
        from .visual_transfer_ui import tooltip
        tooltip(self.settings_button, "Configuration")
        info = ttk.Button(header, text="ⓘ", width=3, command=self.translation_help)
        info.pack(side="right")
        self.auto_merge_button = ttk.Button(header, text="Auto merge", command=self.auto_merge.start)
        self.auto_merge_button.pack(side="right", padx=(0, 6))
        from .visual_harmonization_ui import open_harmonization
        ttk.Button(header, text="Recalculate harmonization…", command=lambda: open_harmonization(self)).pack(side="right", padx=6)
        info.bind("<Enter>", lambda event: self.show_tooltip(info))
        info.bind("<Leave>", lambda event: self.hide_tooltip())
        info.bind("<FocusIn>", lambda event: self.show_tooltip(info))
        info.bind("<FocusOut>", lambda event: self.hide_tooltip())
        body = ttk.Panedwindow(root, orient="horizontal")
        body.grid(row=1, column=0, sticky="nsew", padx=10)
        left, right = ttk.Frame(body, padding=5), ttk.Frame(body, padding=10)
        body.add(left, weight=3)
        body.add(right, weight=3)
        # Table columns otherwise consume most of the initial window width.
        def balance_panes(event):
            if event.width > 1:
                body.unbind("<Configure>", balance_binding)
                body.sashpos(0, event.width // 2)
        balance_binding = body.bind("<Configure>", balance_panes)
        left.columnconfigure(0, weight=1)
        left.rowconfigure(3, weight=1)
        self.filter_var = tk.StringVar(value="Needs review")
        filters = ttk.Combobox(left, textvariable=self.filter_var, state="readonly",
                              values=REVIEW_FILTERS, height=len(REVIEW_FILTERS))
        filters.grid(row=0, column=0, sticky="ew", pady=(0, 6))
        self.filter_box = filters
        filters.bind("<<ComboboxSelected>>", lambda event: self.refresh_list(filters_changed=True))
        self.hide_similar = tk.BooleanVar(value=True)
        self.family_filter = None
        self.family_filter_label = None
        self.clear_family_button = None
        self.selected_frames_filter = None
        self.search = tk.StringVar()
        self.search_match_case = tk.BooleanVar(value=False)
        self.search_whole_word = tk.BooleanVar(value=False)
        self.search_regex = tk.BooleanVar(value=False)
        self._search_refresh_job = None
        self._changing_search_options = False
        search_controls = ttk.Frame(left)
        search_controls.grid(row=2, column=0, sticky="ew", pady=(0, 6))
        search_controls.columnconfigure(0, weight=1)
        ttk.Label(search_controls, text="Search Track / Proposed text").grid(row=0, column=0, sticky="w")
        search_line = ttk.Frame(search_controls)
        search_line.grid(row=1,column=0,sticky="ew",pady=(0,6))
        search_line.columnconfigure(0,weight=1)
        entry = ttk.Entry(search_line, textvariable=self.search)
        entry.grid(row=0,column=0,sticky="ew")
        ttk.Button(search_line, text="×", width=2, command=lambda: self.search.set("")).grid(
            row=0, column=1, padx=(3, 0))
        for column,label,variable in ((2,"Match case",self.search_match_case),
                                      (3,"Whole word",self.search_whole_word),(4,"Regex",self.search_regex)):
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
        ttk.Label(confidence_controls, text=" | ").pack(side="left")
        self.hide_children_box = ttk.Checkbutton(confidence_controls, text="Hide children", variable=self.hide_similar,
                                                 command=self.toggle_hide_similar)
        self.hide_children_box.pack(side="left")
        self.family_separator = ttk.Label(confidence_controls, text=" | ")
        self.family_filter_label = ttk.Label(
            confidence_controls, text="", background="#fff176", foreground="#000000", padding=(4, 1))
        self.clear_family_button = ttk.Button(confidence_controls, text="Clear", command=self.clear_family_filter)
        self.selected_frames_controls = ttk.Frame(confidence_controls)
        self.selected_frames_label = ttk.Label(self.selected_frames_controls,
            text="Elements from selected frames", background="#fff176", foreground="#000000", padding=(4, 1))
        self.selected_frames_label.configure(cursor="hand2")
        self.selected_frames_label.bind("<Button-1>", self.open_selected_frames)
        self.selected_frames_label.pack(side="left")
        self.clear_selected_frames_button = ttk.Button(self.selected_frames_controls, text="Clear",
                                                       command=self.clear_selected_frames_filter)
        self.clear_selected_frames_button.pack(side="left", padx=(5, 0))
        self.item_count = ttk.Label(confidence_controls, text="0 items", anchor="e")
        self.item_count.pack(side="right", padx=(8, 0))
        self.confidence_mode.trace_add("write", lambda *args: self.refresh_list(filters_changed=True))
        self.confidence_threshold.trace_add("write", lambda *args: self.refresh_list(filters_changed=True))
        self.search.trace_add("write", lambda *args: self.schedule_search_refresh())
        self.tree = ttk.Treeview(left, columns=("frame", "frame_time", "family", "text", "characters", "confidence", "source_dict", "target_dict", "included", "short", "harmonization"), show="tree headings", selectmode="extended")
        bind_table_range_selection(self.tree, lambda row: setattr(self, "_range_anchor", row),
                                   lambda: getattr(self, "_range_anchor", None))
        for column, title in self.table_headings():
            self.tree.heading(column, text=title, command=lambda c=column: self.sort_by(c))
        self.tree.column("#0", width=100, stretch=False)
        self.tree.column("frame", width=80, minwidth=50, stretch=False)
        self.tree.column("frame_time", width=85, stretch=False, anchor="e")
        self.tree.column("family", width=105, stretch=False)
        self.tree.column("harmonization", width=85, minwidth=50, stretch=False)
        self.tree.column("text", width=190)
        self.tree.column("characters", width=55, stretch=False, anchor="e")
        self.tree.column("confidence", width=65, stretch=False)
        for column in ("source_dict", "target_dict"):
            self.tree.column(column, width=100, stretch=False, anchor="e")
        for column in ("included", "short"):
            self.tree.column(column, width=55, stretch=False, anchor="center")
        self.tree.tag_configure("harmonization-group", background="#d6eaff")
        self.tree.tag_configure("needs-review", foreground="#000000")
        self.tree.tag_configure("okay", foreground="#000000", background=REVIEW_OK_BACKGROUND)
        self.tree.tag_configure("excluded", foreground="#000000", background=REVIEW_EMPTY_BACKGROUND)
        self.tree.grid(row=3, column=0, sticky="nsew")
        scroll = ttk.Scrollbar(left, orient="vertical", command=self.tree.yview)
        scroll.grid(row=3, column=1, sticky="ns")
        self.tree.configure(yscrollcommand=scroll.set)
        horizontal = ttk.Scrollbar(left, orient="horizontal", command=self.tree.xview)
        horizontal.grid(row=4, column=0, sticky="ew")
        self.tree.configure(xscrollcommand=horizontal.set)
        self.tree.bind("<<TreeviewSelect>>", self.select)
        self.tree.bind("<Double-Button-1>", self.open_text_frame)
        self.tree.bind("<Delete>", self.exclude_selected)
        self.tree.bind("<Control-a>", self.select_all)
        self.tree.bind("<Control-A>", self.select_all)
        self.tree.bind("<Command-a>", self.select_all)
        self.tree.bind("<Button-3>", self.context_menu)
        self.tree.bind("<Control-Button-1>", self.mac_context_menu)
        self.copy_text_menu = tk.Menu(self.tree, tearoff=False)
        self.copy_text_menu.add_command(label="Copy to selected", command=self.copy_to_selected_texts)
        self.copy_text_menu.add_command(label="cancel copy", command=self.cancel_copy_selected_texts)
        self.menu = tk.Menu(self.tree, tearoff=False)
        self.menu.add_command(label="Copy -> similar", command=self.save_and_apply_to_similar)
        self.menu.add_command(label="Reject -> similar", command=self.reject_selected_and_open_similar)
        self.menu.add_command(label="Copy -> selected", command=self.start_copy_selected_texts)
        self.harmonization_menu = tk.Menu(self.menu, tearoff=False)
        self.menu.add_cascade(label="Harmonization", menu=self.harmonization_menu)
        self.menu.add_separator()
        self.menu.add_command(label="Reject all text in this frame", command=lambda:self.frame_action("reject"))
        self.menu.add_command(label="Show all in this frame", command=lambda:self.frame_action("show"))
        self.menu.add_command(label="Show frames displaying element", command=self.show_frames_showing_element)
        self.menu.add_command(label="Show frames containing element", command=lambda: self.show_frames_showing_element(include_hidden=True))
        self.menu.add_command(label="Frame -> similar frame(s)", command=lambda:self.frame_action("transfer"))
        self.menu.add_separator()
        self.menu.add_command(label="View frame family", command=lambda:self.frame_action("family"))
        # One vertical stack: the editor container owns all remaining height.
        details = ttk.Frame(right)
        details.pack(fill="x", pady=(0, 5))
        details.columnconfigure(0, weight=1)
        self.show_details = tk.BooleanVar(value=True)
        self.metadata = SelectableLabel(details, text="Choose a track", wraplength=500)
        self.metadata.grid(row=0, column=0, sticky="ew")
        self.metadata.bind("<Configure>", lambda event: self.metadata.configure(wraplength=max(100, event.width)), add="+")
        self.details_button = ttk.Button(details, text="Hide details", command=self.toggle_details)
        self.details_button.grid(row=0, column=1, sticky="ne", padx=(8, 0))
        ttk.Label(right, text="Detected region").pack(anchor="w")
        from .visual_review_preview import ImagePreview
        self.crop_label = ImagePreview(right, width=600, height=170, text="No crop")
        self.crop_label.pack(fill="x", pady=5)
        self.crop_label.bind("<Double-Button-1>", lambda event: self.open_image("crop"))
        self.context_caption = SelectableLabel(right,text="Context frame", wraplength=600)
        self.context_caption.pack(fill="x")
        self.context_label = ImagePreview(right, width=600, height=300, text="No context image")
        self.context_label.pack(fill="x", pady=5)
        self.context_label.bind("<Double-Button-1>", lambda event: self.open_image("context"))
        from .visual_manual_ui import AddTextTool
        self.add_text_tool = AddTextTool(self.context_label, self, lambda: getattr(self, "_context_frame_name", None),
                                       on_loaded=self.show_original_frame)
        from .visual_review_render import FinalTextPreview
        self.final_text_preview = FinalTextPreview(root, self.review_config)
        self.show_final_text = tk.BooleanVar(value=False)
        self.labelled = tk.BooleanVar(value=False)
        self.framed = tk.BooleanVar(value=False)
        self._context_original = None
        render_controls = ttk.Frame(right)
        render_controls.pack(fill="x", pady=(0, 5))
        self.show_final_text_box = ttk.Checkbutton(render_controls, text="Render text", variable=self.show_final_text,
                                                  command=self.toggle_show_final_text)
        self.show_final_text_box.pack(side="right", anchor="n")
        self.render_language = tk.StringVar(value="")
        self.render_language_box = ttk.Combobox(render_controls, textvariable=self.render_language,
                                               state="readonly", width=9)
        self.render_language_box.bind("<<ComboboxSelected>>", self.change_render_language)
        self.labelled_box = ttk.Checkbutton(render_controls, text="Labelled", variable=self.labelled,
                                           command=self.toggle_labelled)
        self.labelled_box.pack(side="right", padx=(0, 6), anchor="n")
        self.framed_box = ttk.Checkbutton(render_controls, text="Framed", variable=self.framed,
                                         command=self.toggle_framed)
        self.framed_box.pack(side="right", padx=(0, 6), anchor="n")
        self.original = ttk.Frame(right)
        self.original.pack(fill="x", pady=5)
        self.original.columnconfigure(0, weight=1)
        from tkinter import font as tkfont
        self.reference_font = tkfont.nametofont("TkDefaultFont").copy()
        self.reference_font.configure(weight="bold", underline=True)
        self.references = {}
        for row, title in enumerate(("Original OCR", "Translated", "Source text")):
            frame = ttk.Frame(self.original)
            frame.grid(row=row, column=0, sticky="ew")
            link = copyable_control(ttk.Label(frame, text=title, font=self.reference_font, cursor="hand2", takefocus=True))
            link.pack(side="left", anchor="n", padx=(0, 8))
            if title == "Translated":
                self.retranslate_button = ttk.Button(frame,text="Translate again",width=15,command=self.retranslate)
                self.retranslate_button.pack(side="right",padx=(6,0))
            value = SelectableLabel(frame, wraplength=480)
            value.pack(side="left", fill="x", expand=True)
            link.bind("<Button-1>", lambda event, t=title: self.show_reference(t))
            link.bind("<Return>", lambda event, t=title: self.show_reference(t))
            self.references[title] = (frame, value)
        self.coverage_labels = {}
        for row, key, title in ((3, "dictionary_review", "Source dictionary"),
                                (4, "translation_dictionary_review", "Translation dictionary")):
            label = copyable_control(ttk.Label(self.original, wraplength=600, cursor="hand2"))
            label.grid(row=row, column=0, sticky="ew", pady=2)
            label.bind("<Button-1>", lambda event, k=key, t=title: self.show_coverage(k, t))
            self.coverage_labels[key] = (label, title)
        controls = ttk.Frame(right)
        controls.pack(fill="x", pady=5)
        ttk.Label(controls, text="Source language:").pack(side="left", padx=(0, 5))
        self.language_var = tk.StringVar()
        self.language_box = ttk.Combobox(controls, textvariable=self.language_var, width=10, state="readonly")
        self.language_box.pack(side="left")
        self.auto_merge_edit_button = ttk.Button(self.original, text="Merge & edit",
                                                 command=lambda: self.auto_merge.merge(True))
        self.auto_merge_edit_button.grid(row=1, column=1, sticky="e", padx=(8, 0))
        self.continue_merge_button = ttk.Button(self.original, text="Continue merge", command=self.auto_merge.continue_edit)
        self.continue_merge_button.grid(row=1, column=1, sticky="e", padx=(8, 0))
        self.auto_merge_continue_button = ttk.Button(self.original, text="Merge & continue", command=self.auto_merge.merge)
        self.auto_merge_continue_button.grid(row=3, column=1, sticky="e", padx=(8, 0))
        self.auto_merge_return_button = ttk.Button(self.original, text="Return to elements",
                                                  command=self.auto_merge.return_to_elements)
        self.auto_merge_return_button.grid(row=4, column=1, sticky="e", padx=(8, 0))
        self.auto_merge_skip_button = ttk.Button(controls, text="Don't merge", command=self.auto_merge.skip)
        self.auto_merge_cancel_line = ttk.Frame(right)
        ttk.Button(self.auto_merge_cancel_line, text="Cancel merge", command=self.auto_merge.cancel).pack(side="right")
        self.included_var = tk.BooleanVar(value=False)
        self.hidden_in_frame_var = tk.BooleanVar(value=False)
        editors = ttk.Frame(right)
        self.editor_container = editors
        editors.pack(fill="both", expand=True, pady=(5, 0))
        self.auto_merge.update_controls()
        self.field_hint = SelectableLabel(editors, text="", wraplength=620)
        self.field_hint.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 5))
        self.field_hint.grid_remove()
        self.field_hint.bind("<Configure>", lambda event: self.field_hint.configure(wraplength=max(100, event.width)), add="+")
        editors.columnconfigure(0, weight=1, uniform="text_editors")
        editors.columnconfigure(1, weight=1, uniform="text_editors")
        editors.rowconfigure(2, weight=1)
        source_header = ttk.Frame(editors)
        source_header.grid(row=1, column=0, sticky="ew", padx=(0, 6))
        self.source_title = SelectableLabel(source_header, text="Source text")
        self.source_title.pack(side="left")
        ttk.Button(source_header, text="Remove line breaks",
                   command=self.remove_line_breaks).pack(side="left", padx=(8, 0))
        self.editor = tk.Text(editors, height=3, width=30, wrap="word", undo=True)
        self.editor.grid(row=2, column=0, sticky="nsew", padx=(0, 6), pady=(2, 0))
        self.translation_header = ttk.Frame(editors)
        self.translation_header.grid(row=1, column=1, sticky="ew", padx=(6, 0))
        self.translation_title = SelectableLabel(self.translation_header, text="Translation")
        self.translation_title.pack(side="left")
        ttk.Button(self.translation_header, text="Remove line breaks",
                   command=self.remove_line_breaks).pack(side="left", padx=(8, 0))
        self.translation_editor = tk.Text(editors, height=3, width=30, wrap="word", undo=True)
        self.translation_editor.grid(row=2, column=1, sticky="nsew", padx=(6, 0), pady=(2, 0))
        from .visual_language_config_ui import editor_menu
        for widget, field in ((self.editor, "text"), (self.translation_editor, "translated_text")):
            widget.bind("<Button-3>", lambda event, widget=widget, field=field: editor_menu(self, widget, field, event))
            if root.tk.call("tk", "windowingsystem") == "aqua":
                widget.bind("<Control-Button-1>", lambda event, widget=widget, field=field: editor_menu(self, widget, field, event))
        buttons = ttk.Frame(left)
        buttons.grid(row=5, column=0, columnspan=2, sticky="ew", pady=8)
        self.review_actions = buttons
        buttons.columnconfigure(1, weight=1)
        self.action_group = HorizontalActionGroup(buttons)
        self.action_group.grid(row=0, column=1, sticky="ew", padx=(8, 0))
        acceptance = self.action_group.content
        self.accept_button = ttk.Button(acceptance, text="Accept / save edits", command=self.accept)
        self.accept_button.pack(side="right")
        self.save_similar_button = ttk.Button(acceptance, text="Save & apply to similar", command=self.save_and_apply_to_similar)
        self.save_similar_button.pack(side="right", padx=(4, 4))
        self.save_selected_button = ttk.Button(acceptance, text="Save & apply to selected",
                                               command=self.save_and_apply_to_selected)
        self.save_selected_button.pack(side="right", padx=(0, 4))
        self.reject_similar_button = ttk.Button(acceptance, text="Reject & apply to similar",
                                                command=self.reject_and_apply_to_similar)
        self.reject_similar_button.pack(side="right")
        review_flags = ttk.Frame(buttons)
        review_flags.grid(row=1, column=0, sticky="w", pady=(6, 0))
        edit_actions = ttk.Frame(buttons)
        edit_actions.grid(row=1, column=1, sticky="e", pady=(6, 0))
        self.included_box = ttk.Checkbutton(review_flags, text="Included", variable=self.included_var,
                                            command=self.toggle_inclusion, state="disabled")
        self.done_var = tk.BooleanVar(value=False)
        self.done_box = ttk.Checkbutton(review_flags, text="Done", variable=self.done_var,
                                        command=self.toggle_done, state="disabled")
        self.done_box.pack(side="left", padx=(0, 8))
        self.included_box.pack(side="left", padx=(0, 8))
        self.hidden_in_frame_box = ttk.Checkbutton(
            review_flags, text="Hidden in this frame", variable=self.hidden_in_frame_var,
            command=self.toggle_hidden_in_frame, state="disabled")
        self.hidden_in_frame_box.pack(side="left", padx=(0, 8))
        self.undo_button = ttk.Button(edit_actions, text="Undo", width=6, command=self.undo)
        self.undo_button.pack(side="left")
        self.redo_button = None
        self.discard_button = ttk.Button(edit_actions, text="Discard edits", command=self.show_current)
        self.discard_button.pack(side="left", padx=(4, 0))
        navigation = ttk.Frame(buttons)
        navigation.grid(row=0, column=0, sticky="nw")
        self.previous_frame_button = ttk.Button(navigation, text="Prev. frame", command=lambda: self.navigate_frame(-1))
        self.previous_frame_button.pack(side="left", padx=(0, 4))
        self.previous_button = ttk.Button(navigation, text="Previous", command=lambda: self.navigate(-1))
        self.previous_button.pack(side="left")
        self.next_button = ttk.Button(navigation, text="Next", command=lambda: self.navigate(1))
        self.next_button.pack(side="left", padx=(4, 0))
        self.next_frame_button = ttk.Button(navigation, text="Next frame", command=lambda: self.navigate_frame(1))
        self.next_frame_button.pack(side="left", padx=(4, 0))
        self.status = tk.StringVar(value=("Each decision is saved as you work. Closing exports compressed JSON."
                                          if use_sqlite else "Each decision is saved immediately. A temporary backup is kept until this window closes."))
        footer = ttk.Frame(left, padding=(0, 4, 0, 8))
        footer.grid(row=6, column=0, columnspan=2, sticky="ew")
        self.footer = footer
        footer.columnconfigure(2, weight=1)
        self.copy_text_button = ttk.Button(footer, text="Copy to selected",
                                           command=self.copy_to_selected_texts)
        self.cancel_copy_text_button = ttk.Button(footer, text="Cancel copy",
                                                  command=self.cancel_copy_selected_texts)
        status_label = SelectableLabel(footer, textvariable=self.status, wraplength=420)
        self.status_label = status_label
        self._status_label_colors = {name: status_label.cget(name) for name in ("background", "foreground")}
        status_label.grid(row=0, column=2, sticky="ew")
        status_label.bind("<Configure>", lambda event: status_label.configure(wraplength=max(100, event.width)), add="+")
        self.activity_text = tk.StringVar()
        self.activity_font = tkfont.nametofont("TkDefaultFont").copy()
        self.activity_font.configure(weight="bold")
        self.activity_label = SelectableLabel(left, textvariable=self.activity_text, font=self.activity_font,
                                        foreground="#000000", background="#ffff00",
                                        padding=0, wraplength=420)
        self.activity_label.grid(row=7, column=0, columnspan=2, sticky="ew", pady=(0, 8))
        self.activity_label.bind("<Configure>", lambda event: self.activity_label.configure(wraplength=max(100, event.width)), add="+")
        self.activity_label.grid_remove()
        def copy_control_captions(widget):
            if widget.winfo_class() in ("TLabel", "TButton", "TCheckbutton"):
                copyable_control(widget)
            for child in widget.winfo_children():
                copy_control_captions(child)
        copy_control_captions(root)
        from .visual_review_preview import ReviewPreviewLayout
        self.preview_layout = ReviewPreviewLayout(right, (self.crop_label, self.context_label), editors)
        root.bind("<Control-Return>", lambda event: self.accept())
        root.bind("<Control-Delete>", lambda event: self.reject())
        root.bind("<Escape>", self.cancel_active_mode)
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
        return (("#0", "Track"), ("frame", "Frame"), ("frame_time", "Frame (t)"),
                ("family", "Family"), ("text", "Proposed text"),
                ("characters", "Chars"), ("confidence", "OCR"),
                ("source_dict", "Dictionary"), ("target_dict", "Translation dict."),
                ("included", "Incl."), ("short", "Short"), ("harmonization", "Harmon."))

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
        if not self.session or not self.identifier:
            return
        identifier = self.identifier
        included = bool(self.included_var.get())
        dirty = self.dirty()
        self._pending_inclusion = (identifier, included)
        if dirty:
            self.refresh_coverage_cells()
        self.status.set(f"{'Include' if included else 'Exclude'} change for {identifier} will save when you leave this text.")

    def update_hidden_in_frame(self, name=None):
        if not hasattr(self, "hidden_in_frame_box"):
            return
        from .visual_timeline import hidden_at
        frame = next((frame for frame in getattr(self, "_search_frames", []) if frame["name"] == name), None)
        available = bool(self.session and self.identifier and frame and self.identifier in frame["track_ids"])
        self.hidden_in_frame_box.configure(state="normal" if available else "disabled")
        self.hidden_in_frame_var.set(bool(available and hidden_at(self.session.track(self.identifier), frame["timestamp"])))

    def toggle_hidden_in_frame(self):
        if not self.session or not self.identifier:
            return
        from tkinter import messagebox
        name = self.selected_frame_name()
        identifier = self.identifier
        hidden = bool(self.hidden_in_frame_var.get())
        try:
            if not hidden:
                self.ensure_save_worker()
            self.session.set_hidden_in_frame(self.identifier, name, hidden)
        except Exception as error:
            self.update_hidden_in_frame(name)
            messagebox.showerror("Could not change frame visibility", str(error), parent=self.root)
            return
        # Keep unsaved editor contents and pending inclusion changes intact.
        self.final_text_preview.invalidate()
        self.update_final_text_preview()
        browser = getattr(self, "_frame_browser", None)
        if browser is not None and browser.window.winfo_exists():
            browser.refresh()
        if self.filter_var.get() == "Overlapping elements" and not self.dirty() and not getattr(self, "_pending_inclusion", None):
            self.refresh_list(force=True)
        self.status.set(f"{identifier} {'hidden' if hidden else 'restored'} in {name}; other frames unchanged.")

    def toggle_done(self):
        if not self.session or not self.identifier:
            return
        identifier = self.identifier
        previous = copy.deepcopy(self.session.track(identifier))
        self.session._begin_edit([identifier])
        track = self.session.track(identifier)
        track["done"] = bool(self.done_var.get())
        track.setdefault("review_history", []).append({
            "action": "mark-done" if track["done"] else "unmark-done",
            "time": datetime.now(timezone.utc).isoformat(),
        })
        try:
            self.session._commit_edit([(identifier, previous)])
        except Exception:
            track.clear()
            track.update(previous)
            self.done_var.set(bool(previous.get("done", False)))
            raise
        self.refresh_list(preferred=self.identifier, force=True)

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
            if self.rejection_choice(identifiers) != "reject":
                return "break"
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
        if not track.get("enabled", True):
            return "excluded"
        return "okay" if track.get("done", False) else "needs-review"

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
                                           defaultextension=".json", filetypes=[("Visual JSON", "*.json *.json.gz")])
        if not path:
            return
        path = Path(path).expanduser().resolve()
        from .video_translation import is_visual_json_path
        if not is_visual_json_path(path):
            messagebox.showerror("Choose a JSON filename", "The review copy must use .json or .json.gz.", parent=self.root)
            return
        if session.store is not None and not path.name.lower().endswith(".json.gz"):
            path = path.with_name(path.name + ".gz")
        if path.exists():
            messagebox.showerror("Choose a new file", "Choose a filename that does not exist, to preserve existing files.", parent=self.root)
            return
        if session.store is not None:
            try:
                session.store.retarget(path)
                if session.save_queue.error:
                    session.save_queue.submit(session.document, retry=True)
                self.status.set(f"Review will export to {path} on close.")
            except Exception as error:
                messagebox.showerror("Could not choose a review export", str(error), parent=self.root)
            return
        assessor = session.save_queue.assessor
        from .visual_review_frames import rebase_review_directory
        session.document = rebase_review_directory(session.document, session.path, path)
        session.save_queue.shutdown(wait=False)
        session.path, session.fingerprint = path, None
        session.backup_path = path.with_name(path.stem + (
            ".review-backup.json.gz" if path.name.lower().endswith(".json.gz") else ".review-backup.json"))
        session.enable_background_saves(assessor, self.config_path, self.auto_install,
                                        getattr(self, "translation_threads", 1))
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
        changed = set()
        full_refresh = self._opening_check
        if saver:
            while True:
                try:
                    kind, sequence, result = saver.events.get_nowait()
                except queue.Empty:
                    break
                if kind == "saved":
                    session.fingerprint = saver.fingerprint
                    changed.update(session.merge_dictionary_results(result))
                    refresh = True
                    self._opening_check = False
                elif kind == "translation-error":
                    self.status.set(result)
                    messagebox.showerror("Translation failed; source saved", result, parent=self.root)
                else:
                    full_refresh = True
                    self._opening_check = False
                    self._after_saves = None
                    refresh = True
                    self._save_message = f"Save failed; edits remain in memory: {result}"
                    self.status.set(self._save_message)
                    self.retry_save_button.pack(side="right", padx=4)
                    self.save_copy_button.pack(side="right", padx=4)
                    messagebox.showerror("Could not save review", self._save_message, parent=self.root)
            if refresh:
                self._translation_busy = (self._retranslation_future is not None or
                                          any(track.get("_translation_request") for track in session.document["tracks"]))
                self.sync_translation_editor()
                if self.dirty():
                    if changed:
                        self.refresh_coverage_cells(changed)
                elif not full_refresh and changed:
                    self.refresh_after_decision(changed, preferred=self.identifier)
                elif full_refresh:
                    self.refresh_list(preferred=self.identifier, force=True)
                self.update_references()
            message = ("Save failed — edits retained" if saver.error else
                       "Preparing frame changes…" if getattr(self, "_pending_transfers", 0) else
                       "Translating / Saving…" if saver.pending and self._translation_busy else
                       "Checking dictionaries / Saving…" if saver.pending else "Saved")
            self.save_status.set(message)
            if (not saver.pending and not saver.error and not getattr(self, "_pending_transfers", 0)
                    and self._after_saves):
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
        elif self._retranslation_future is not None:
            busy, detail = True, "Translating the selected text with its recorded backend…"
        elif getattr(self, "_pending_transfers", 0):
            busy, detail = True, "Preparing frame families and matching text in the background…"
        else:
            busy = bool(saver and saver.pending and kind in ("translation", "ocr"))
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

    def refresh_coverage_cells(self, identifiers=None):
        """Evidence completion must not discard an editor that changed during a save."""
        for track in self.session.document["tracks"]:
            if identifiers is not None and track["id"] not in identifiers:
                continue
            if self.tree.exists(track["id"]):
                self.tree.item(track["id"], tags=(self.track_tag(track),))
                self.tree.set(track["id"], "source_dict", self.coverage_cell(track, "dictionary_review"))
                self.tree.set(track["id"], "target_dict", self.coverage_cell(track, "translation_dictionary_review"))
                self.tree.set(track["id"], "included", "Yes" if track.get("enabled", True) else "No")
                self.tree.set(track["id"], "short", "Yes" if self.short_status(track)[0] else "No")
        if self.identifier:
            self.included_var.set(self.session.track(self.identifier).get("enabled", True))
        if getattr(self, "_harmonization_role_cache", None):
            from .visual_harmonization_ui import highlight_group
            highlight_group(self)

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

    def transfer_frames_async(self, sources, frames, mode, completed, allow_ambiguous=False, matching=None, *, direct=False,
                              complete_review=False):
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
                    result = session.prepare_frame_transfer(original, sources, frames, mode, allow_ambiguous, matching,
                                                            direct=direct, complete_review=complete_review)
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
                    count = session.commit_frame_transfer(*result, propagate=not (direct or complete_review or mode == "replace_layout"))
            except Exception as failure:
                error = failure
            self._pending_transfers -= 1
            completed(count, error)

        start()
        self.root.after(25, poll)

    def declare_frame_children_async(self, parent, children, completed):
        """Prepare against an immutable snapshot; rebase before a short Tk commit."""
        import queue
        import threading
        session = self.session
        children = tuple(children)
        results = queue.Queue()
        self._pending_transfers = getattr(self, "_pending_transfers", 0) + 1
        self.update_activity()

        def start():
            original = session.document
            def worker():
                try:
                    results.put((original, session.prepare_frame_children(original, parent, children), None))
                except Exception as error:
                    results.put((original, None, error))
            threading.Thread(target=worker, name="visual-family-declaration", daemon=True).start()

        def poll():
            try:
                original, result, error = results.get_nowait()
            except queue.Empty:
                self.root.after(25, poll)
                return
            if self.session is not session:
                error = ValueError("The review document changed; the family declaration was cancelled.")
            elif session.document is not original:
                start()
                self.root.after(25, poll)
                return
            count = None
            try:
                if error is None:
                    working, undo, count = result
                    session.commit_family_update(working, undo)
            except Exception as failure:
                count, error = None, failure
            self._pending_transfers -= 1
            try:
                completed(count, error)
            finally:
                self.update_activity()

        try:
            start()
            self.root.after(25, poll)
        except Exception as error:
            self._pending_transfers -= 1
            completed(None, error)
            self.update_activity()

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
        ttk.Label(tip, text="Save your review, then run translate-video-text with\n--input pointing to this visual JSON.\nClick ⓘ for commands and workflow details.", padding=10).pack()

    def translation_help(self):
        import os
        import shlex
        import subprocess
        import sys
        self.hide_tooltip()
        document = self.session.document if self.session else {}
        source = document.get("source_language", "de")
        target = document.get("target_language", "en")
        path = str(self.session.path) if self.session else "REVIEWED.visual.json"
        arguments = [sys.executable, "-m", "video_audio_translator", "translate-video-text",
                    "--input", path, "--source-language", source, "--target-language", target,
                    "--translation-output", "NEW-TARGET.visual.json",
                    "--overwrite"]
        command = subprocess.list2cmdline(arguments) if os.name == "nt" else shlex.join(arguments)
        self.text_dialog("Start translation", "Save your review first. Run this command from the repository root; choose a NEW output JSON path different from your reviewed input. It translates and renders the video.\n\n" + command +
            "\n\nFor another language, change --target-language and the output JSON filename. A translated JSON can be your reviewed source: translation always uses corrected SOURCE text and its language, never the previous translation. Matching cache entries are reused.\n\nTo render saved translation edits without translating again, use --input YOUR-TRANSLATED.visual.json --skip translate with the matching target language.\n\nAdd --translated-audio PATH to replace the narration during rendering. Rerunning OCR rebuilds detections and replaces review decisions; use visual JSON as --input to preserve them. For a fresh translation of one source label, use Translate again beside Translated; it reuses the backend/settings recorded in this JSON. OCR confidence filtering here only changes which rows are shown.")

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

    def remove_line_breaks(self):
        for editor in (self.editor, self.translation_editor):
            text = editor.get("1.0", "end-1c")
            flattened = text.replace("\r\n", "\n").replace("\r", "\n").replace("\n", " ")
            while "  " in flattened:
                flattened = flattened.replace("  ", " ")
            if flattened != text:
                editor.edit_separator()
                auto_separators = editor.cget("autoseparators")
                editor.configure(autoseparators=False)
                try:
                    editor.delete("1.0", "end")
                    editor.insert("1.0", flattened)
                finally:
                    editor.configure(autoseparators=auto_separators)
                    editor.edit_separator()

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
        pending_ocr = bool(track.get('_manual_ocr_request'))
        self.editor.configure(state='disabled' if pending_ocr else 'normal')
        self.translation_editor.configure(state='disabled' if pending_ocr else 'normal')
        if ((track.get("manual_created") or track.get('merged_from')) and track["text"] != baseline[0]
                and self.editor.get("1.0", "end-1c") == baseline[0]):
            self.editor.delete("1.0", "end")
            self.editor.insert("1.0", track["text"])
            self.editor.edit_reset()
            self.editor.edit_modified(False)
            baseline = (track["text"], baseline[1], baseline[2])
            self._editor_values = baseline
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
            self.session.enable_background_saves(config_path=self.config_path, auto_install=self.auto_install,
                                                 translation_threads=getattr(self, "translation_threads", 1))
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
            from .visual_retranslation import translate_again
            document = {
                "source": copy.deepcopy(self.session.document.get("source", {})),
                "processing": copy.deepcopy(self.session.document.get("processing", {})),
                "source_language": self.session.document.get("source_language"),
                "target_language": self.session.document.get("target_language"),
            }
            identifier = self.identifier
            self._translation_model_request = (self.session, identifier, source.strip(), language)
            self._translation_editor_request = self.translation_editor.get("1.0", "end-1c")
            threads = getattr(self, "translation_threads", 1)
            self._retranslation_future = self._retranslation_executor.submit(
                translate_again, document, source, language, self.config_path, self.auto_install,
                **({"threads": threads} if threads != 1 else {}))
            self._translation_busy = True
            self.update_activity()
            self.update_references()
            self.status.set(f"Translating {identifier} with its recorded backend. The result will remain editable until you save it.")
            self._translation_job = self.root.after(100, self.poll_retranslation)
        except Exception as error:
            messagebox.showerror("Could not translate again", str(error), parent=self.root)

    def poll_retranslation(self):
        from tkinter import messagebox
        self._translation_job = None
        future = self._retranslation_future
        if future is None or not future.done():
            self._translation_job = self.root.after(100, self.poll_retranslation)
            return
        self._retranslation_future = None
        self._translation_busy = bool(self.session and any(
            track.get("_translation_request") for track in self.session.document["tracks"]))
        try:
            translated, provenance = future.result()
            request = getattr(self, '_translation_model_request', None)
            current = (self.session, self.identifier, self.editor.get("1.0", "end-1c").strip(),
                       self.language_var.get())
            if (request != current or self.translation_editor.get("1.0", "end-1c") !=
                    self._translation_editor_request):
                self.status.set("Translation finished after the selected text or editor changed; current edits were kept. Use Translate again for the current text.")
                return
            if request:
                self._translation_model_result = (*request, provenance)
            self.translation_editor.delete("1.0", "end")
            self.translation_editor.insert("1.0", translated)
            self.translation_editor.edit_modified(False)
            self._translation_manually_edited = False
            self.status.set("Translation is ready in the editor. Review it, then use Accept / save edits when you want to save it.")
        except Exception as error:
            messagebox.showerror("Could not translate again", str(error), parent=self.root)
            self.status.set("Translation failed; your edits remain in the editor.")
        finally:
            self.update_references()
            self.update_activity()

    def sort_by(self, column):
        if not self.discard_allowed():
            return
        self.sort_reverse = not self.sort_reverse if column == self.sort_column else False
        self.sort_column = column
        self.refresh_list(preferred=self.identifier, force=True)

    @staticmethod
    def _frame_label(track, matching_frame=None):
        frame = frame_references(track).get(matching_frame, {"image": matching_frame}) if matching_frame else {}
        if not frame:
            frame = track.get("review_frame", {})
        image = Path(frame.get("image") or "").stem
        if not image and matching_frame:
            image = Path(matching_frame).stem
        timestamp = frame.get("timestamp")
        if type(timestamp) not in (int, float):
            timestamp = track["start"]
        return image, f"{timestamp:.2f}s"

    @staticmethod
    def _matching_search_frame(track, query, matches_search, extra_frames=()):
        if not query:
            return None
        references = frame_references(track)
        names = list(dict.fromkeys([*references, *extra_frames]))
        matches = [name for name in names if matches_search(name)]
        if not matches:
            return None
        folded = query.strip().replace("\\", "/").rsplit("/", 1)[-1].casefold()
        exact = [name for name in matches
                 if name.casefold() == folded or Path(name).stem.casefold() == Path(folded).stem.casefold()]
        if exact:
            return exact[0]
        return min(matches, key=lambda name: (references.get(name, {}).get("timestamp", track["start"]), name))

    def _family_label(self, track):
        families = getattr(self, "_active_family_map", None)
        if families is None:
            from .visual_frame_similarity import frame_family_map
            families = frame_family_map(self.session.document)
        if not families:
            return "—"
        names = [families[name] for name in frame_references(track) if name in families]
        return Path(names[0]).stem if names else "—"

    def track_family_ids(self, family_map, membership=None):
        result = {}
        membership = self.search_frame_membership() if membership is None else membership
        for track in self.session.document["tracks"]:
            names = set(frame_references(track)) | set(membership.get(track["id"], ()))
            families = {family_map[name] for name in names if name in family_map}
            if families:
                result[track["id"]] = families
        return result

    def _show_family_filter(self, family):
        if family is None:
            self.family_filter_label.pack_forget()
            self.clear_family_button.pack_forget()
            self.family_separator.pack_forget()
            return
        self.family_filter_label.configure(text=f"Family: {Path(family).stem}")
        self.family_separator.pack(side="left")
        self.family_filter_label.pack(side="left")
        self.clear_family_button.pack(side="left", padx=(5, 0))

    def clear_family_filter(self):
        self.family_filter = None
        self._show_family_filter(None)
        self.refresh_list(force=True, filters_changed=True)

    def selected_frame_track_ids(self, names):
        self.search_frame_membership()
        frames = [frame for frame in self._search_frames if frame["name"] in names]
        identifiers = {identifier for frame in frames for identifier in frame["track_ids"]}
        timestamps = sorted({frame["timestamp"] for frame in frames})
        # Include timeline members without scanning every track for every frame.
        from .visual_timeline import display_spans
        for track in self.session.document["tracks"]:
            for start, end in display_spans(track):
                index = bisect_left(timestamps, start)
                if index < len(timestamps) and timestamps[index] < end:
                    identifiers.add(track["id"])
                    break
        return identifiers

    def set_selected_frames_filter(self, names):
        self.show_current()
        self._defer_refresh = True
        try:
            self.selected_frames_filter = frozenset(names)
            self.family_filter = None
            self._show_family_filter(None)
            self.filter_var.set("All")
            self.confidence_mode.set("At least")
            self.confidence_threshold.set("0")
            self.search.set("")
        finally:
            self._defer_refresh = False
        self.selected_frames_label.configure(text=f"Elements from selected frames ({len(self.selected_frames_filter)})")
        self.selected_frames_controls.pack(side="left", after=self.hide_children_box, padx=(8, 0))
        self.refresh_list(force=True, filters_changed=True)

    def open_selected_frames(self, event=None):
        names = self.selected_frames_filter
        if not names or not self.session or self._opening_check or not self.save_edits_before_navigation():
            return
        browser = self._frame_browser
        if browser is None or not browser.window.winfo_exists():
            browser = self._frame_browser = FrameReviewWindow(self)
        browser.focus_frames(names)
        browser.window.lift()
        browser.tree.focus_set()

    def clear_selected_frames_filter(self, *, refresh=True):
        self.selected_frames_filter = None
        self.selected_frames_controls.pack_forget()
        if refresh:
            self.refresh_list(force=True, filters_changed=True)

    def select_all(self, event=None):
        self.tree.selection_set(self.tree.get_children())
        return "break"

    def mac_context_menu(self, event):
        if self.root.tk.call("tk", "windowingsystem") == "aqua":
            return self.context_menu(event)

    def context_menu(self, event):
        if getattr(self, "auto_merge", None) and self.auto_merge.active:
            return self.auto_merge.popup(event)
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
            menu = self.copy_text_menu if getattr(self, "_copy_text_source", None) is not None else self.menu
            if menu is self.menu:
                self.update_selection_actions()
                self.update_merge_menu()
                from .visual_harmonization_ui import update_group_menu
                update_group_menu(self)
            try:
                menu.tk_popup(event.x_root, event.y_root)
            finally:
                menu.grab_release()
        return "break"

    def update_selection_actions(self):
        from tkinter import TclError
        from .visual_timeline import hidden_at
        labels = ("Accept selected", "Reject selected", "Hide selected", "Unhide selected")
        for label in labels:
            try:
                self.menu.delete(label)
            except TclError:
                pass
        tracks = [self.session.track(identifier) for identifier in self.tree.selection()]
        frames = {frame['name']: frame for frame in frame_index(self.session.document)}
        states = [(track, frames.get(self.selected_frame_name(track['id']))) for track in tracks]
        actions = (
            (any(not track.get('enabled', True) for track in tracks), labels[0], lambda: self.bulk_decide('accepted')),
            (any(track.get('enabled', True) for track in tracks), labels[1], lambda: self.bulk_decide('rejected')),
            (any(track.get('enabled', True) and frame and not hidden_at(track, frame['timestamp']) for track, frame in states), labels[2], lambda: self.bulk_hide_selected(True)),
            (any(frame and hidden_at(track, frame['timestamp']) for track, frame in states), labels[3], lambda: self.bulk_hide_selected(False)),
        )
        position = 0
        for show, label, command in actions:
            if show:
                self.menu.insert_command(position, label=label, command=command)
                position += 1

    def bulk_hide_selected(self, hidden):
        from tkinter import messagebox
        identifiers = list(self.tree.selection())
        if not identifiers or not self.save_edits_before_navigation():
            return
        # Each selected item uses its own context frame.
        try:
            if not hidden:
                self.ensure_save_worker()
            from .visual_rejection import prepare_hide
            working, previous = self.session.document, {}
            for identifier in identifiers:
                name = self.selected_frame_name(identifier)
                if name:
                    working, changes = prepare_hide(working, [identifier], [name], hidden=hidden)
                    previous.update(changes)
            if previous:
                self.session.commit_frame_transfer(working, previous, propagate=False)
            self.refresh_list(force=True)
        except Exception as error:
            messagebox.showerror("Could not update visibility", str(error), parent=self.root)

    def update_merge_menu(self):
        from tkinter import TclError
        for label in ("Merge selected", "Split element", "Delete element"):
            try:
                self.menu.delete(label)
            except TclError:
                pass
        position = self.menu.index("Copy -> selected") + 1
        identifier = getattr(self, "_context_track_id", None) or self.identifier
        if self.session and identifier and self.session.track(identifier).get("manual_created"):
            self.menu.insert_command(position, label="Delete element", command=self.delete_text_element)
            position += 1
        if len(self.tree.selection()) > 1:
            self.menu.insert_command(position, label="Merge selected", command=self.merge_selected)
            position += 1
        identifier = getattr(self, "_context_track_id", None) or self.identifier
        if self.session and identifier and self.session.track(identifier).get("merged_from"):
            self.menu.insert_command(position, label="Split element", command=self.split_element)

    def delete_text_element(self):
        from tkinter import messagebox
        identifier = getattr(self, "_context_track_id", None) or self.identifier
        if not self.session or not identifier or not self.save_edits_before_navigation():
            return
        try:
            self.ensure_save_worker()
            self.session.delete_text_region(identifier)
            self._context_track_id = None
            if self.identifier == identifier:
                self.identifier = None
            self.refresh_list(preferred=identifier, force=True)
        except Exception as error:
            messagebox.showerror("Could not delete element", str(error), parent=self.root)

    def merge_selected(self):
        from tkinter import messagebox
        if not self.session or self._opening_check:
            return
        identifiers = list(self.tree.selection())
        if len(identifiers) < 2:
            return
        rows = list(self.tree.get_children())
        if not self.save_edits_before_navigation():
            return
        try:
            self.ensure_save_worker()
            identifier = self.session.merge_selected(identifiers, frame_name=self.selected_frame_name())
        except Exception as error:
            messagebox.showerror("Could not merge elements", str(error), parent=self.root)
            return
        # Keep manual merges in their original list slot until explicit review,
        # including while background translation and saves refresh the table.
        held = set(getattr(self, "_manual_merge_ids", ())) - set(identifiers)
        held.add(identifier)
        self._manual_merge_ids = held
        first = next(index for index, row in enumerate(rows) if row in identifiers)
        self._manual_merge_order = [row for row in rows if row not in identifiers]
        self._manual_merge_order.insert(first, identifier)
        from .visual_review_settings import auto_translate_after_merge
        if has_translation_languages(self.session.document) and auto_translate_after_merge(self.session.document):
            try:
                track = self.session.track(identifier)
                self.session.request_translation(identifier, track["text"],
                                                 track.get("language", self.session.document["source_language"]))
            except Exception as error:
                self.refresh_list(preferred=identifier, force=True)
                messagebox.showerror("Could not queue translation", str(error), parent=self.root)
                return
            self.refresh_list(preferred=identifier, force=True)
            self.status.set(f"Merged element {identifier} saved; fresh translation queued.")
        else:
            self.refresh_list(preferred=identifier, force=True)
            self.status.set(f"Merged {len(identifiers)} elements into {identifier}; originals retained in JSON.")

    def split_element(self):
        from tkinter import messagebox
        if not self.session or self._opening_check:
            return
        identifier = getattr(self, "_context_track_id", None) or self.identifier
        if not identifier or not self.save_edits_before_navigation():
            return
        try:
            self.ensure_save_worker()
            originals = self.session.split_element(identifier)
        except Exception as error:
            messagebox.showerror("Could not split element", str(error), parent=self.root)
            return
        if self.filter_var.get() == "Merged" or self.filter_var.get().startswith("Merge candidates ("):
            self.filter_var.set("All")
        self.refresh_list(preferred=originals[0], force=True)
        visible = [source_id for source_id in originals if self.tree.exists(source_id)]
        if visible:
            self.tree.selection_set(visible)
        pending = sum(bool(self.session.track(source_id).get("_translation_request")) for source_id in originals)
        self.status.set(f"Restored {len(originals)} original elements; {identifier} retained in JSON."
                        + (f" {pending} missing translations queued." if pending else ""))

    def open_similar_texts(self, identifier=None, source_ids=None):
        if not self.session or self._opening_check or not self.save_edits_before_navigation():
            return
        if source_ids is None:
            identifier = identifier or getattr(self,"_context_track_id",None) or self.identifier
            source_ids = [identifier] if identifier else []
        source_ids = list(dict.fromkeys(source_ids))
        if not source_ids:
            return
        self.show_current()
        current = getattr(self,"_text_similarity",None)
        if current is not None and current.window.winfo_exists():
            if current.session is self.session and current.source_ids == source_ids:
                current.window.lift()
                return
            current.window.destroy()
        from .visual_text_similarity_ui import TextSimilarityReview
        self._text_similarity = TextSimilarityReview(self,source_ids)

    def reject_selected_and_open_similar(self):
        from tkinter import messagebox
        if not self.session or self._opening_check or not self.tree.selection():
            return
        identifiers = list(self.tree.selection())
        if not self.discard_allowed():
            return
        try:
            if self.rejection_choice(identifiers) != "reject":
                return
            self.session.decide_many(identifiers, "rejected", "text")
        except Exception as error:
            messagebox.showerror("Could not reject selected texts", str(error), parent=self.root)
            return
        self._pending_inclusion = None
        self.refresh_after_decision([key for key, _ in self.session.undo_stack[-1]],
                                    preferred=self.identifier)
        self.status.set(f"Rejected {len(identifiers)} selected texts. Finding similar texts…")
        self.open_similar_texts(source_ids=identifiers)

    def save_and_apply_to_selected(self):
        self.start_copy_selected_texts(accept=True)

    def text_filter_signature(self):
        return (id(self.session), self.filter_var.get(), self.search.get(),
                self.search_match_case.get(), self.search_whole_word.get(), self.search_regex.get(),
                self.confidence_mode.get(), self.confidence_threshold.get(),
                self.hide_similar.get(), self.family_filter, self.selected_frames_filter)

    def start_copy_selected_texts(self, *, accept=False):
        if not self.session or not self.identifier or self._opening_check:
            return
        source_id = self.identifier if accept else (getattr(self, "_context_track_id", None) or self.identifier)
        # Freeze membership before saving: accepting the source can resolve the
        # very warning/filter that made it visible in the first place.
        self._copy_text_source = source_id
        self._copy_filter_signature = self.text_filter_signature()
        if self._search_refresh_job is not None:
            self.root.after_cancel(self._search_refresh_job)
            self._search_refresh_job = None
        if accept:
            saved = self.decide("accepted", advance=False) is not None
        else:
            saved = self.save_edits_before_navigation()
        if not saved:
            self.cancel_copy_selected_texts()
            return
        if accept:
            self.show_current()
        self.status_label.configure(background="#fff176", foreground="#000000")
        self.copy_text_button.grid(row=0, column=0, padx=(0, 6))
        self.cancel_copy_text_button.grid(row=0, column=1, padx=(0, 8))
        self.status.set(f"Copy mode: source {source_id}. Select destination text elements, then click Copy to selected.")

    def cancel_copy_selected_texts(self):
        self._copy_text_source = None
        self.status_label.configure(**self._status_label_colors)
        self.copy_text_button.grid_remove()
        self.cancel_copy_text_button.grid_remove()
        # Escape must keep an unsaved editor draft intact. Its next navigation
        # or save will refresh normally now that copy mode has ended.
        if not self.dirty() and not getattr(self, "_pending_inclusion", None):
            self.refresh_list(preferred=self.identifier, force=True)
        self.status.set("Text copy cancelled.")

    def cancel_active_mode(self, event=None):
        if self._copy_text_source is not None:
            self.cancel_copy_selected_texts()
        return "break"

    def copy_to_selected_texts(self):
        from tkinter import messagebox
        if (not self.session or not self._copy_text_source or self._opening_check or
                not self.tree.selection()):
            return
        source_id = self._copy_text_source
        target_ids = [identifier for identifier in self.tree.selection() if identifier != source_id]
        if not target_ids:
            self.status.set("Select one or more destination texts along with the source text.")
            return
        if not self.save_edits_before_navigation():
            return
        source = self.session.track(source_id)
        if not source.get("text", "").strip():
            messagebox.showerror("Could not copy text", "The source text is empty.", parent=self.root)
            return
        try:
            edits = {identifier: (source["text"], source.get("language")) for identifier in target_ids}
            auto_translate = self.session.document.get("stage") == "translated"
            if auto_translate:
                self.ensure_save_worker()
            self.session.decide_many(target_ids, "accepted", "text", edits=edits,
                                     auto_translate=auto_translate)
        except Exception as error:
            messagebox.showerror("Could not copy text", str(error), parent=self.root)
            return
        self._pending_inclusion = None
        self._copy_text_source = None
        self.status_label.configure(**self._status_label_colors)
        self.copy_text_button.grid_remove()
        self.cancel_copy_text_button.grid_remove()
        self.refresh_list(force=True)
        self.status.set(f"Copied source text from {source_id} to {len(target_ids)} selected texts." +
                        (" Fresh translations are queued." if auto_translate else ""))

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
        if action == "family":
            from .visual_frame_similarity import frame_family_map
            self.clear_selected_frames_filter(refresh=False)
            family = frame_family_map(self.session.document).get(name)
            # Clear the track query on every family-view action, including
            # frames with no saved group, before any early return.
            self.search.set("")
            if family is None:
                self.refresh_list(force=True)
                return
            self.family_filter = family
            self._show_family_filter(family)
            self.hide_similar.set(False)
            self.filter_var.set("All")
            self.refresh_list(force=True)
        elif action == "show":
            self.set_frame_filter(name)
        elif action == "reject":
            from .visual_rejection import frame_rejection_ids
            rejection_frames = (frames_with_parent_children(self.session.document, names)
                                if self.hide_similar.get() else names)
            track_ids = frame_rejection_ids(self.session.document, list(available.values()), rejection_frames)
            try:
                if self.rejection_choice(track_ids, frames=rejection_frames) != "reject":
                    return
                self.session.decide_many(track_ids,"rejected","text", propagate=False)
                self.refresh_list(force=True)
            except Exception as error:
                messagebox.showerror("Could not save review",str(error),parent=self.root)
        else:
            self.open_frames(name=name)
            browser = self._frame_browser
            if browser is not None and browser.tree.exists(name) and browser.tree.focus() == name:
                browser.open_transfer()

    def set_frame_filter(self,name):
        """Caller resolved unsaved edits; replace any prior frame/family scope."""
        self._defer_refresh = True
        try:
            self.search_regex.set(False)
            self.search_whole_word.set(False)
            self.search_match_case.set(False)
        finally:
            self._defer_refresh = False
        # Navigation is an exact membership filter, not a text/filename query.
        self.set_selected_frames_filter([name])

    def bulk_decide(self, action):
        from tkinter import messagebox
        if not self.session or not self.tree.selection():
            return
        def needs_decision(track):
            if action == 'accepted':
                return not (track.get('enabled', True) and track.get('reviewed')
                            and track.get('review_status') == 'accepted')
            return track.get('enabled', True) or (track.get('auto_rejection_review') and not track.get('reviewed'))
        identifiers = [identifier for identifier in self.tree.selection()
                       if needs_decision(self.session.track(identifier))]
        if not identifiers:
            return
        field = "text"
        if action == "accepted" and field == "translated_text" and any(
                not self.session.track(identifier).get(field) for identifier in identifiers):
            messagebox.showinfo("Missing translations", "Some selected entries have no translation. Switch to OCR text to accept their source text, or translate them first.", parent=self.root)
            return
        if not self.discard_allowed():
            return
        try:
            if action == "rejected" and self.rejection_choice(identifiers) != "reject":
                return
            self.session.decide_many(identifiers, action, field,
                                     auto_translate=self.async_saves and self.session.document.get("stage") == "translated")
        except Exception as error:
            messagebox.showerror("Could not save review", str(error), parent=self.root)
            return
        self._manual_merge_ids = set(getattr(self, "_manual_merge_ids", ())) - set(identifiers)
        self.refresh_after_decision([key for key, _ in self.session.undo_stack[-1]])
        verb = "Queued" if self.session.save_queue else "Saved"
        self.status.set(f"{verb} {len(identifiers)} selected texts: {action}. " + self.status.get())

    def rejection_choice(self, identifiers, *, frames=None, parent=None):
        from .visual_rejection import affected_frames, choose_rejection

        frame_action = frames is not None
        if frames is None:
            scope = getattr(self, "selected_frames_filter", None)
            frames = scope if scope else [self.selected_frame_name(identifier) for identifier in identifiers]
        frames = set(frames) - {None}
        affected = affected_frames(self.session.document, identifiers, frames, propagate=not frame_action)
        if not affected:
            return "reject"
        action = choose_rejection(parent or self.root,
                                  [f"{frame['name']} — {frame_timestamp(frame['timestamp'])}" for frame in affected],
                                  text_elements=not frame_action)
        if action == "hide":
            self.session.hide_in_frames(identifiers, frames)
            # Like the explicit Hide in this frame control, retain editor drafts.
            if self.dirty():
                self.refresh_coverage_cells()
                self.final_text_preview.invalidate()
                self.update_final_text_preview()
                browser = getattr(self, "_frame_browser", None)
                if browser is not None and browser.window.winfo_exists():
                    browser.refresh()
            else:
                self.refresh_list(preferred=self.identifier, force=True)
            self.status.set("Hidden in the selected context frames; elements remain enabled in other frames.")
        return action

    def load(self, path):
        if self.session and getattr(self, "_pending_transfers", 0):
            self.after_pending_saves(lambda: self.load(path))
            return
        if self.session and self.session.save_queue and self.session.save_queue.pending:
            self.after_pending_saves(lambda: self.load(path))
            return
        if self.session and self.session.save_queue and self.session.save_queue.error:
            self.after_pending_saves(lambda: self.load(path))
            return
        resolved = Path(path).expanduser().resolve()
        for candidate in getattr(self, "_sessions", []):
            if candidate.store is not None and resolved in (candidate.path, candidate.store.path):
                if self.session is not candidate:
                    self.install_session(candidate)
                return
        if self.async_loading:
            self.load_in_background(path)
            return
        self.install_session(ReviewSession(path, self.review_directory, self.config_path,
                                           use_sqlite=getattr(self, "use_sqlite", False)))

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
                results.put((ReviewSession(path, directory, self.config_path,
                                           use_sqlite=getattr(self, "use_sqlite", False)), None))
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
        self._manual_merge_ids = set()
        self._manual_merge_order = []
        if getattr(self, "auto_merge", None):
            self.auto_merge.plan = None
            self.auto_merge.update_controls()
        self._copy_text_source = None
        self.status_label.configure(**self._status_label_colors)
        self.copy_text_button.grid_remove()
        self.cancel_copy_text_button.grid_remove()
        similar_texts = getattr(self,"_text_similarity",None)
        if similar_texts is not None and similar_texts.window.winfo_exists():
            similar_texts.window.destroy()
        self._text_similarity = None
        if self.async_saves and candidate.save_queue is None:
            assessor = None
            if self.dictionary_check:
                from .visual_dictionary import DictionaryReview
                from .backend_registry import read_config
                assessor = DictionaryReview(read_config(self.config_path), config_path=self.config_path,
                                            auto_install=self._dictionary_auto_install)
            candidate.enable_background_saves(assessor, self.config_path, self.auto_install,
                                              getattr(self, "translation_threads", 1))
        if self._frame_browser is not None:
            if self._frame_browser.window.winfo_exists():
                self._frame_browser.window.destroy()
            self._frame_browser = None
        self.session = candidate
        if candidate.store is not None and self.redo_button is None:
            from tkinter import ttk
            self.redo_button = ttk.Button(self.undo_button.master, text="Redo", width=6, command=self.redo)
            self.redo_button.pack(side="left", after=self.undo_button)
        elif candidate.store is None and self.redo_button is not None:
            self.redo_button.destroy()
            self.redo_button = None
        self.selected_frames_filter = None
        self.selected_frames_controls.pack_forget()
        filter_options = (*REVIEW_FILTERS, *TRANSLATION_FILTERS) if has_translation_languages(candidate.document) else REVIEW_FILTERS
        self.filter_box.configure(values=filter_options, height=len(filter_options))
        if self.filter_var.get() not in filter_options:
            self.filter_var.set("Needs review")
        settings = candidate.document.get("processing", {}).get("visual_review", {})
        self.show_final_text.set(settings.get("show_final_text", self.show_final_text.get()))
        self.labelled.set(settings.get("labelled", False) is True)
        self.framed.set(settings.get("framed", False) is True)
        self.hide_similar.set(settings.get("hide_children", self.hide_similar.get()))
        self.show_details.set(settings.get("show_details", True) is not False)
        languages = preview_languages(candidate.document)
        selected_language = settings.get("render_language")
        self.render_language.set(selected_language if selected_language in languages else
                                 candidate.document.get("target_language") or next(iter(languages), ""))
        self.render_language_box.configure(values=languages)
        if len(languages) > 1:
            self.render_language_box.pack(side="right", before=self.labelled_box, padx=(0, 8), anchor="n")
        else:
            self.render_language_box.pack_forget()
        self.update_details_visibility()
        if candidate not in self._sessions:
            self._sessions.append(candidate)
        self._save_message = ""
        if self.session.store is None:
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
        workspace = settings.get("workspace")
        def restore_workspace():
            if self.session is not candidate or getattr(self, "_closed", False):
                return
            if self._opening_check:
                self.root.after(50, restore_workspace)
                return
            from .visual_review_workspace import restore
            restore(self, workspace)
        if workspace:
            if self._opening_check:
                self.root.after(50, restore_workspace)
            else:
                restore_workspace()

    def dirty(self):
        draft = getattr(self, "_hidden_editor_draft", None)
        if draft and draft["session"] is self.session:
            return True
        if not self.session or not self.identifier:
            return False
        track = self.session.track(self.identifier)
        baseline = getattr(self, "_editor_values", (track["text"], track.get("translated_text", ""),
                                                    track.get("language", self.session.document["source_language"])))
        return (self.editor.get("1.0", "end-1c").strip() != baseline[0].strip() or
                self.translation_editor.get("1.0", "end-1c").strip() != baseline[1].strip() or
                self.language_var.get() != baseline[2])

    def discard_allowed(self):
        """Resolve unsaved edits before the caller continues its action."""
        from tkinter import messagebox
        if not self.dirty() and not getattr(self, "_pending_inclusion", None):
            return True
        save = messagebox.askyesnocancel("Unsaved edits", "Save edits before continuing?", parent=self.root)
        if save is None:
            return False
        if save:
            previous_done = self.done_var.get()
            self.done_var.set(True)
            if self.save_edits_before_navigation(refresh=False):
                return True
            self.done_var.set(previous_done)
            return False
        self._pending_inclusion = None
        self._hidden_editor_draft = None
        self._translation_manually_edited = False
        self.show_current()
        return True

    def open_file(self):
        from tkinter import filedialog, messagebox
        if getattr(self, "auto_merge", None) and self.auto_merge.active:
            self.auto_merge.cancel()
            if self.auto_merge.active:
                return
        if not self.discard_allowed():
            return
        path = filedialog.askopenfilename(parent=self.root, title="Open visual-text JSON",
                                          filetypes=[("Visual review files", "*.json *.json.gz *.sqlite *.sqlite3")])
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
            if not self.save_edits_before_navigation():
                return "break"
            self.identifier = row
            self.tree.selection_set(row)
            self.tree.focus(row)
            self.show_current()
        self.open_frames()
        return "break"

    def show_frames_showing_element(self, *, include_hidden=False):
        identifier = getattr(self, "_context_track_id", None) or self.identifier
        if not self.session or not identifier or self._opening_check or not self.save_edits_before_navigation():
            return
        browser = self._frame_browser
        if browser is None or not browser.window.winfo_exists():
            browser = self._frame_browser = FrameReviewWindow(self)
        browser.show_element_frames(identifier, include_hidden=include_hidden)
        browser.window.lift()

    def open_frames(self, name=None):
        if not self.session or self._opening_check or not self.save_edits_before_navigation():
            return
        name = name or self.selected_frame_name()
        if self._frame_browser is None or not self._frame_browser.window.winfo_exists():
            self._frame_browser = FrameReviewWindow(self)
        if name:
            self._frame_browser.focus_frame(name)
        # Returning from frame review lowers this window beneath the text
        # window. Raise and focus it after the potentially lengthy refresh.
        self._frame_browser.window.deiconify()
        self._frame_browser.window.lift()
        self._frame_browser.tree.focus_set()

    def search_frame_membership(self):
        # Source edits and metric updates replace document snapshots but preserve
        # sample membership. Avoid rebuilding the full frame index on every save.
        from .visual_timeline import display_spans
        signature = (id(self.session), id(self.session.document.get("frame_ocr")),
                     tuple((track["id"], tuple(display_spans(track))) for track in self.session.document["tracks"]))
        if getattr(self,"_search_frame_signature",None) != signature:
            self._search_frame_signature = signature
            # Search and previews need membership/timestamps, not the geometry
            # and raw/corrected text summaries used by transfer matching.
            self._search_frames = frame_index(self.session.document)
            self._search_frame_names = {}
            for frame in self._search_frames:
                for identifier in frame["track_ids"]:
                    self._search_frame_names.setdefault(identifier,[]).append(frame["name"])
        return self._search_frame_names

    def selected_frame_name(self, identifier=None):
        identifier = identifier or self.identifier
        context = getattr(self, "_image_selection_context", None)
        if (context and context[:2] == (self.session, identifier)
                and (self.selected_frames_filter is None or context[2] in self.selected_frames_filter)):
            return context[2]
        auto = getattr(self, "auto_merge", None)
        if auto and auto.active and auto.plan.frame in auto.plan.membership.get(identifier, set()):
            return auto.plan.frame
        if not self.session or not identifier:
            return None
        names = self.search_frame_membership().get(identifier,[])
        if self.filter_var.get() == "Overlapping elements":
            positive = self.overlapping_review_frames()[0]
            matching = [frame for frame in self._search_frames if frame["name"] in positive and
                        identifier in frame["track_ids"]]
            if matching:
                start = self.session.track(identifier)["start"]
                return min(matching, key=lambda frame: (abs(frame["timestamp"] - start), frame["name"]))["name"]
        if self.selected_frames_filter is not None:
            selected_names = [name for name in names if name in self.selected_frames_filter]
            if len(selected_names) == 1:
                return selected_names[0]
            if selected_names:
                names = selected_names
        if self.family_filter is not None:
            family_names = [name for name in names if self._active_family_map.get(name) == self.family_filter]
            if family_names:
                track = self.session.track(identifier)
                start = track.get("start", 0.0)
                timestamp_by_name = {frame["name"]: frame.get("timestamp", start)
                                     for frame in getattr(self, "_search_frames", [])}
                return min(family_names, key=lambda name: (abs(timestamp_by_name.get(name, start) - start), name))
        search = self.search.get().strip().casefold()
        exact = [name for name in names if search in (name.casefold(),Path(name).stem.casefold())] if search else []
        if len(exact) == 1:
            return exact[0]
        track = self.session.track(identifier)
        context = self.session.image_paths(track)[1]
        image = track.get("review_frame", {}).get("image") or track.get("review_image")
        if context or image:
            return context.name if context else str(image).replace("\\","/").rsplit("/",1)[-1]
        timestamps = {frame["name"]: frame.get("timestamp", track["start"])
                      for frame in getattr(self, "_search_frames", [])}
        return min(names, key=lambda name: (abs(timestamps.get(name, track["start"]) - track["start"]), name)) if names else None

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
        self.refresh_list(filters_changed=True)

    def schedule_search_refresh(self):
        if self._search_refresh_job is not None:
            self.root.after_cancel(self._search_refresh_job)
        self._search_refresh_job = self.root.after(500, self._run_search_refresh)

    def _run_search_refresh(self):
        self._search_refresh_job = None
        self.refresh_list(filters_changed=True)

    def toggle_hide_similar(self):
        value = self.hide_similar.get()
        if not self.discard_allowed():
            self.hide_similar.set(not value)
            return
        try:
            self.save_review_view_settings()
        except Exception as error:
            from tkinter import messagebox
            self.hide_similar.set(not value)
            messagebox.showerror("Could not save view settings", str(error), parent=self.root)
            return
        browser = self._frame_browser
        if browser is not None and browser.window.winfo_exists():
            browser._navigation_frame = None
        self.refresh_list(force=True, filters_changed=True)

    def save_review_view_settings(self):
        if self.session:
            self.session.save_view_settings(show_final_text=self.show_final_text.get(),
                                            hide_children=self.hide_similar.get(),
                                            show_details=self.show_details.get(),
                                            labelled=self.labelled.get(),
                                            framed=self.framed.get(),
                                            render_language=self.render_language.get() or None)

    def change_render_language(self, event=None):
        if not self.session:
            return
        document = self.session.document
        previous = document.get("processing", {}).get("visual_review", {}).get("render_language")
        languages = preview_languages(document)
        if previous not in languages:
            previous = document.get("target_language") or next(iter(languages), "")
        try:
            self.save_review_view_settings()
        except Exception as error:
            from tkinter import messagebox
            self.render_language.set(previous)
            messagebox.showerror("Could not save view settings", str(error), parent=self.root)
        self.update_final_text_preview()
        browser = self._frame_browser
        if browser is not None and browser.window.winfo_exists():
            browser.show_frame()

    def update_details_visibility(self):
        if self.show_details.get():
            self.metadata.grid()
        else:
            self.metadata.grid_remove()
        self.details_button.configure(text="Hide details" if self.show_details.get() else "Show details")
        self.preview_layout.schedule()

    def toggle_details(self):
        previous = self.show_details.get()
        self.show_details.set(not previous)
        try:
            self.save_review_view_settings()
        except Exception as error:
            from tkinter import messagebox
            self.show_details.set(previous)
            messagebox.showerror("Could not save view settings", str(error), parent=self.root)
        self.update_details_visibility()

    def toggle_framed(self):
        value = self.framed.get()
        try:
            self.save_review_view_settings()
        except Exception as error:
            from tkinter import messagebox
            self.framed.set(not value)
            messagebox.showerror("Could not save view settings", str(error), parent=self.root)
        self.update_final_text_preview()
        browser = getattr(self, "_frame_browser", None)
        if browser is not None and browser.window.winfo_exists():
            browser.show_frame()

    def toggle_labelled(self):
        value = self.labelled.get()
        try:
            self.save_review_view_settings()
        except Exception as error:
            from tkinter import messagebox
            self.labelled.set(not value)
            messagebox.showerror("Could not save view settings", str(error), parent=self.root)
        self.update_final_text_preview()
        browser = getattr(self, "_frame_browser", None)
        if browser is not None and browser.window.winfo_exists():
            browser.show_frame()

    def toggle_show_final_text(self):
        value = self.show_final_text.get()
        try:
            self.save_review_view_settings()
        except Exception as error:
            from tkinter import messagebox
            self.show_final_text.set(not value)
            messagebox.showerror("Could not save view settings", str(error), parent=self.root)
        self.update_final_text_preview()
        browser = self._frame_browser
        if browser is not None and browser.window.winfo_exists():
            browser.show_frame()

    def overlapping_review_frames(self):
        self.search_frame_membership()
        signature = (id(self.session.document), self.session.fingerprint)
        if getattr(self, "_overlap_signature", None) != signature:
            from .visual_review_overlap import overlapping_frames
            self._overlap_result = overlapping_frames(self.session.document, self._search_frames,
                max_position_percent=self.final_text_preview.settings.get("text_motion_max_position_percent", 15.0))
            self._overlap_signature = signature
        return self._overlap_result

    def refresh_list(self, preferred=None, force=False, filters_changed=False):
        # OCR replacement and undo can remove the item currently in the editor.
        # Reconcile it before dirty checks or draft capture dereference its ID.
        if self.session and self.identifier and not any(
                track["id"] == self.identifier for track in self.session.document["tracks"]):
            preferred = preferred or self.identifier
            self.identifier = None
            self._context_track_id = None
        if force and getattr(self, "_hidden_editor_draft", None) and not self.discard_allowed():
            return
        if getattr(self, "_copy_text_source", None) is not None:
            signature = self.text_filter_signature()
            if not filters_changed and signature == self._copy_filter_signature:
                return
        if self._search_refresh_job is not None:
            self.root.after_cancel(self._search_refresh_job)
            self._search_refresh_job = None
        if getattr(self,"_defer_refresh",False):
            return
        if not self.session:
            return
        if self._opening_check:
            return
        if not force and not self.discard_allowed():
            return
        auto = getattr(self, "auto_merge", None)
        auto_scope = auto.scope() if auto else None
        import math
        try:
            threshold = float(self.confidence_threshold.get())
            if not math.isfinite(threshold) or not 0 <= threshold <= 100:
                raise ValueError()
        except ValueError:
            self.status.set("Enter an OCR confidence threshold from 0 to 100 percent.")
            return
        from .visual_review_search import track_search
        from .visual_frame_similarity import frame_parent_map, frame_family_map
        child_frames, parent_frames = frame_parent_map(self.session.document)
        family_map = frame_family_map(self.session.document)
        self._active_family_map = family_map
        frame_membership = self.search_frame_membership()
        track_families = self.track_family_ids(family_map, frame_membership) if self.family_filter is not None else {}
        search = self.search.get()
        normalized_frame_query = search.strip().replace("\\", "/").rsplit("/", 1)[-1].casefold()
        known_frame_names = {name for names in frame_membership.values() for name in names} if normalized_frame_query else set()
        explicit_frame_matches = {
            name for name in known_frame_names
            if name.casefold() == normalized_frame_query or
            Path(name).stem.casefold() == Path(normalized_frame_query).stem.casefold()
        } if normalized_frame_query else set()
        hidden_children = set()
        scoped_ids = (self.selected_frame_track_ids(self.selected_frames_filter)
                      if self.selected_frames_filter is not None else None)
        if self.hide_similar.get():
            child_frame_names = set(child_frames)
            grouped_frames = set(child_frames) | set(parent_frames)
            for track in self.session.document["tracks"]:
                if scoped_ids is not None and track["id"] in scoped_ids:
                    continue
                references = set(frame_references(track)) | set(frame_membership.get(track["id"], ()))
                if not references.isdisjoint(explicit_frame_matches):
                    continue
                if (not references.isdisjoint(child_frame_names) and
                        not any(name in parent_frames or name not in grouped_frames for name in references)):
                    hidden_children.add(track["id"])
        if auto_scope is not None:
            scoped_ids, hidden_children, search = auto_scope, set(), ""
        try:
            matches_search = track_search(search, match_case=self.search_match_case.get(),
                                          whole_word=self.search_whole_word.get(),regex=self.search_regex.get())
        except ValueError as error:
            self.status.set(str(error))
            return
        selected = self.tree.selection()
        preferred = preferred or self.identifier
        editor_draft = None
        if self.identifier and (self.dirty() or getattr(self, "_pending_inclusion", None)):
            editor_draft = dict(session=self.session, identifier=self.identifier,
                source=self.editor.get("1.0", "end-1c"), translation=self.translation_editor.get("1.0", "end-1c"),
                language=self.language_var.get(), baseline=self._editor_values)
        self._loading = True
        remaining_rows = set(self.tree.get_children())
        desired_rows = []
        mode = "All" if auto_scope is not None else self.filter_var.get()
        from .visual_harmonization_groups import FILTERS as harmonization_filters
        from .visual_harmonization_ui import review_roles, row_label
        harmonization_roles = review_roles(self)
        if mode in harmonization_filters:
            hidden_children.clear()
        overlap_names, overlap_ids = self.overlapping_review_frames() if mode == "Overlapping elements" else (None, None)
        merge_candidates = None
        if mode in ("Merge candidates (vertical)", "Merge candidates (horizontal)"):
            from .visual_merge import merge_candidate_ids
            merge_candidates = merge_candidate_ids(self.session.document,
                                                   "vertical" if mode.endswith("(vertical)") else "horizontal")
        ocr_threshold = self.current_thresholds()["ocr_confidence_percent"]
        extra_frames = frame_membership if search else {}
        def sort_key(track):
            frame = track.get("review_frame", {})
            if self.sort_column in ("source_dict", "target_dict"):
                evidence = track.get("dictionary_review" if self.sort_column == "source_dict" else "translation_dictionary_review") or {}
                coverage = evidence.get("coverage_percent")
                # Missing coverage sorts last, in either direction.
                return coverage if coverage is not None else (-float("inf") if self.sort_reverse else float("inf"))
            # Evaluate only the selected key; family/character analysis is costly
            # across thousands of tracks and irrelevant to the default ID sort.
            return {"#0": lambda: track["id"].casefold(),
                    "frame": lambda: Path(frame.get("image") or "").stem.casefold(),
                    "frame_time": lambda: frame.get("timestamp", track["start"]),
                    "family": lambda: self._family_label(track).casefold(),
                    "harmonization": lambda: row_label(self, track["id"]).casefold(),
                    "text": lambda: track["text"].casefold(),
                    "characters": lambda: len(track["text"]),
                    "included": lambda: track.get("enabled", True), "short": lambda: self.short_status(track)[0],
                    "confidence": lambda: track["confidence"]}[self.sort_column]()
        columns = ["frame", "frame_time", "family", "harmonization", "included", "short", "text", "characters", "confidence", "source_dict"]
        if any(track.get("translated_text") for track in self.session.document["tracks"]):
            columns.append("target_dict")
        self.tree.configure(displaycolumns=columns)
        for column, title in self.table_headings():
            self.tree.heading(column, text=title + ((" ▼" if self.sort_reverse else " ▲") if column == self.sort_column else ""))
        ordered_tracks = (sorted(self.session.document["tracks"], key=auto.sort_key) if auto_scope is not None else
                          sorted(self.session.document["tracks"], key=sort_key, reverse=self.sort_reverse))
        held = set(getattr(self, "_manual_merge_ids", ())) if auto_scope is None and mode not in harmonization_filters else set()
        held.intersection_update(track["id"] for track in ordered_tracks
                                 if not track.get("merge_hidden") and not track.get("copy_backup"))
        if auto_scope is None:
            self._manual_merge_ids = held
        if held:
            positions = {identifier: index for index, identifier in
                         enumerate(getattr(self, "_manual_merge_order", ()))}
            ordered_tracks.sort(key=lambda track: positions.get(track["id"], len(positions)))
        for track in ordered_tracks:
            if track.get("copy_backup", False) or track.get("merge_hidden", False):
                continue
            # Retained manual merges may bypass review/search filters while
            # awaiting a decision, but never an explicit frame boundary.
            if scoped_ids is not None and track["id"] not in scoped_ids:
                continue
            if track["id"] not in held:
                if mode in harmonization_filters:
                    wanted = {"Harmonization candidates": "Candidate", "Harmonization masters": "Master", "Harmonization subordinates": "Subordinate"}[mode]
                    if harmonization_roles.get(track["id"], {}).get("role") != wanted:
                        continue
                if overlap_ids is not None and track["id"] not in overlap_ids:
                    continue
                if mode == "Merged" and not track.get("merged_from"):
                    continue
                if merge_candidates is not None and track["id"] not in merge_candidates:
                    continue
                if mode in TRANSLATION_FILTERS and not matches_translation_filter(self.session.document, track, mode):
                    continue
                if track["id"] in hidden_children:
                    continue
                if auto_scope is None and self.family_filter is not None and self.family_filter not in track_families.get(track["id"], set()):
                    continue
                if mode == "Low OCR score" and track["confidence"] * 100 >= ocr_threshold:
                    continue
                low_source = self.low_coverage(track.get("dictionary_review"))
                low_target = self.low_coverage(track.get("translation_dictionary_review"))
                if ((mode == "Low source coverage" and not low_source) or
                        (mode == "Low translation coverage" and not low_target) or
                        (mode == "Low coverage in either" and not (low_source or low_target))):
                    continue
                if auto_scope is None and ((self.confidence_mode.get() == "Below" and track["confidence"] >= threshold/100) or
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
            matching_frame = self._matching_search_frame(track, search, matches_search, extra_frames.get(track["id"], []))
            if overlap_names is not None and matching_frame not in overlap_names:
                matching_frame = next((name for name in frame_membership.get(track["id"], ()) if name in overlap_names), None)
            if matching_frame is None and self.selected_frames_filter is not None:
                matching_frame = next((name for name in frame_membership.get(track["id"], ())
                                       if name in self.selected_frames_filter), None)
            if matching_frame is None and self.hide_similar.get():
                matching_frame = next((name for name in frame_membership.get(track["id"], ())
                                       if name in parent_frames), None)
            identifier = track["id"]
            frame_name, frame_time = self._frame_label(track, matching_frame)
            values = (frame_name, frame_time,
                      self._family_label(track), " ".join(track["text"].splitlines())[:70],
                      len(track["text"]), f"{track['confidence']:.1%}",
                      self.coverage_cell(track, "dictionary_review"),
                      self.coverage_cell(track, "translation_dictionary_review"),
                      "Yes" if track.get("enabled", True) else "No",
                      "Yes" if self.short_status(track)[0] else "No", row_label(self, identifier))
            tags = (self.track_tag(track),)
            desired_rows.append(identifier)
            if identifier in remaining_rows:
                remaining_rows.remove(identifier)
                row = self.tree.item(identifier)
                if (tuple(map(str, row["values"])) != tuple(map(str, values)) or
                        tuple(row["tags"]) != tags or row["text"] != identifier):
                    self.tree.item(identifier, text=identifier, values=values, tags=tags)
            else:
                self.tree.insert("", "end", iid=identifier, text=identifier, values=values, tags=tags)
        if remaining_rows:
            self.tree.delete(*remaining_rows)
        if tuple(desired_rows) != self.tree.get_children():
            self.tree.set_children("", *desired_rows)
        self._unresolved_ids = {t["id"] for t in self.session.document["tracks"] if needs_review(t)}
        pending = len(self._unresolved_ids)
        children = self.tree.get_children()
        self.item_count.configure(text=f"{len(children)} items")
        self.status.set(f"{pending} unresolved items · {len(children)} shown · Accept saves edited text; Included controls whether the region is used.")
        chosen = nearest_visible_item(preferred, (track["id"] for track in ordered_tracks), children)
        if chosen is None and editor_draft:
            self._hidden_editor_draft = editor_draft
        self.identifier = chosen
        if chosen:
            self._range_anchor = chosen
            retained = [identifier for identifier in selected if identifier in children]
            self.tree.selection_set(retained if chosen in retained else [chosen])
            self.tree.focus(chosen)
            self.tree.see(chosen)
        self.show_current()
        self._loading = False
        self._family_refresh_pending = False
        if self._copy_text_source is not None:
            self._copy_filter_signature = self.text_filter_signature()
            self.status.set(f"Copy mode: source {self._copy_text_source}. Select destination text elements, then click Copy to selected.")
        if self._frame_browser is not None and self._frame_browser.window.winfo_exists():
            self._frame_browser.refresh()

    def refresh_after_decision(self, identifiers, preferred=None):
        """Prune resolved Needs review rows without rebuilding unrelated table items."""
        if (getattr(self, "_family_refresh_pending", False) or
                getattr(self, "_copy_text_source", None) is not None or
                getattr(self, "_manual_merge_ids", None) or
                (getattr(self, "auto_merge", None) and self.auto_merge.active)):
            self.refresh_list(preferred=preferred, force=True)
            return
        identifiers = set(identifiers)
        if not identifiers:
            return
        tracks = {track["id"]: track for track in self.session.document["tracks"]
                  if track["id"] in identifiers}
        if (self.filter_var.get() != "Needs review" or self._search_refresh_job is not None
                or not hasattr(self, "_unresolved_ids")
                or any(needs_review(track) for track in tracks.values())):
            self.refresh_list(preferred=preferred, force=True)
            return
        if not identifiers:
            return
        selected = self.tree.selection()
        before = self.tree.get_children()
        self._loading = True
        try:
            for identifier in identifiers:
                self._unresolved_ids.discard(identifier)
                if self.tree.exists(identifier):
                    self.tree.delete(identifier)
            children = self.tree.get_children()
            self.item_count.configure(text=f"{len(children)} items")
            self.status.set(f"{len(self._unresolved_ids)} unresolved items · {len(children)} shown · Accept saves edited text; Included controls whether the region is used.")
            chosen = preferred or self.identifier
            if chosen not in children:
                chosen = nearest_visible_item(chosen, before, children)
            self.identifier = chosen
            if chosen:
                self._range_anchor = chosen
                retained = [identifier for identifier in selected if identifier in children]
                self.tree.selection_set(retained if chosen in retained else [chosen])
                self.tree.focus(chosen)
                self.tree.see(chosen)
            self.show_current()
        finally:
            self._loading = False
        if self._frame_browser is not None and self._frame_browser.window.winfo_exists():
            self._frame_browser.refresh()

    def navigate_frame(self, direction):
        if not self.session or not self.save_edits_before_navigation():
            return
        frames = frame_index(self.session.document)
        if not frames:
            return
        scope = self.selected_frames_filter
        current = next(iter(scope)) if scope and len(scope) == 1 else self.selected_frame_name()
        position = next((index for index, frame in enumerate(frames) if frame["name"] == current), None)
        if position is None:
            position = -1 if direction > 0 else len(frames)
        target = position + direction
        if not 0 <= target < len(frames):
            self.status.set("No previous frame." if direction < 0 else "No next frame.")
            return
        self._image_selection_context = None
        self.set_selected_frames_filter([frames[target]["name"]])

    def select(self, event=None):
        if self._loading:
            return
        auto = getattr(self, "auto_merge", None)
        if not self.tree.selection():
            if auto:
                auto.selection_changed()
            return
        if auto and auto.editing:
            auto.selection_changed()
            return
        selected = self.tree.selection()
        chosen = self.tree.focus()
        if chosen not in selected:
            chosen = self.identifier if self.identifier in selected else selected[0]
        if chosen == self.identifier:
            self.update_final_text_preview()
            if auto:
                auto.selection_changed()
            return
        if not self.save_edits_before_navigation():
            self._loading = True
            self.tree.selection_set(self.identifier)
            self._loading = False
            return
        self.identifier = chosen
        self.show_current()
        if auto:
            auto.selection_changed()

    def show_current(self):
        from PIL import Image
        from .visual_harmonization_ui import highlight_group
        highlight_group(self)
        self.final_text_preview.invalidate()
        self._context_original = None
        scope = (self.session, self.identifier)
        if scope != getattr(self, "_translation_edit_scope", None):
            self._translation_manually_edited = False
            self._translation_edit_scope = scope
        self.editor.configure(state="normal")
        self.translation_editor.configure(state="normal")
        self.editor.delete("1.0", "end")
        self.translation_editor.delete("1.0", "end")
        translated = bool(self.session and self.session.document.get("stage") == "translated")
        self.editor.master.columnconfigure(1, weight=1 if translated else 0,
                                           uniform="text_editors" if translated else "")
        for widget in (self.translation_header, self.translation_editor):
            widget.grid() if translated else widget.grid_remove()
        self._images = []
        self._current_image_data = {}
        if not self.session or not self.identifier:
            self._current_image_paths = {}
            self.update_hidden_in_frame()
            self.included_var.set(False)
            self.done_var.set(False)
            self.included_box.configure(state="disabled")
            self.done_box.configure(state="disabled")
            for label, _ in self.coverage_labels.values():
                label.grid_remove()
            self.metadata.configure(text="No items in this view. Select All to inspect unflagged regions.")
            self.crop_label.set_message("No crop selected")
            self.context_label.set_message("No context selected")
            self.update_references()
            self.field_hint.configure(text="")
            self.field_hint.grid_remove()
            return
        track = self.session.track(self.identifier)
        self.included_var.set(track.get("enabled", True))
        self.included_box.configure(state="normal")
        self.done_var.set(bool(track.get("done", False)))
        self.done_box.configure(state="normal")
        self._current_image_paths = dict(zip(("crop", "context"), self.session.image_paths(track)))
        from .visual_review_frames import review_frame_mode, review_frame_path
        if review_frame_mode(self.session.document) != "all":
            self._current_image_paths["context"] = None
        context_frame = None
        name = self.selected_frame_name()
        self.update_hidden_in_frame(name)
        auto = getattr(self, "auto_merge", None)
        if name:
            context_frame = next((frame for frame in self._search_frames if frame["name"] == name),None)
            if context_frame:
                self._current_image_paths["context"] = review_frame_path(self.session, context_frame)
        if self._current_image_paths["context"] is None and context_frame is None:
            context_frame = {"name": name or track["id"], "timestamp":
                             track.get("review_frame", {}).get("timestamp", track["start"])}
        available = bool(track.get("translated_text"))
        self.field_hint.configure(text="" if available else "No translation for this entry. Use Translate again when translation settings are recorded.")
        self.field_hint.grid_remove() if available else self.field_hint.grid()
        self.context_caption.configure(text="Context frame" if self._current_image_paths["context"] else
                                       "Context frame (from original video)")
        if context_frame and name:
            suffix = " (from original video)" if self._current_image_paths["context"] is None else ""
            self.context_caption.configure(text=f"Context frame · {name}{suffix}")
        self.editor.insert("1.0", track["text"])
        self.editor.edit_reset()
        self.translation_editor.insert("1.0", track.get("translated_text", ""))
        if track.get('_manual_ocr_request'):
            self.editor.configure(state="disabled")
            self.translation_editor.configure(state="disabled")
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
            lengths = current_frame_lengths((region for region in self.session.document["tracks"] if region["id"] in members),
                                            timestamp=current_frame["timestamp"])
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
        if track.get("manual_ocr_error"):
            self.metadata.configure(text=self.metadata.cget("text") + "\nOCR error: " +
                                    reference_preview(track["manual_ocr_error"]))
        if discarded:
            reason = discarded.get("reason")
            if reason == "ocr-include-no-match":
                explanation = f"OCR text did not match {discarded.get('pattern')!r}. "
            elif reason == "contained-ocr-region":
                explanation = "OCR region was mostly contained within a larger region. "
            elif reason == 'ocr-low-confidence-and-coverage':
                explanation = (f"OCR confidence {discarded.get('ocr_confidence_percent', 0):.1f}% and "
                               f"dictionary coverage {discarded.get('dictionary_coverage_percent', 0):.1f}%. ")
            elif reason == 'ocr-correction-junk':
                explanation = 'The correction backend classified this text as likely OCR junk. '
            elif reason == "below-minimum-length" and all(
                    key in discarded for key in ("character_count", "minimum_characters")):
                explanation = f"OCR length {discarded['character_count']} < {discarded['minimum_characters']}. "
            else:
                explanation = "Automatically discarded. "
            self.metadata.configure(text=self.metadata.cget("text") +
                "\nInitially discarded: " + explanation +
                ("Accept to restore this region." if not track["enabled"] else "Restored by review."))
        self.update_references()
        for path, label in zip((self._current_image_paths["crop"],self._current_image_paths["context"]), (self.crop_label, self.context_label)):
            if path is None and not (label is self.context_label and context_frame):
                label.set_message("No saved crop available. You can still review and edit the text.")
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
                if label is self.context_label:
                    if (track.get("merged_from") or track.get("manual_created") or track.get("rerun_ocr")) and self._current_image_paths["crop"] is None:
                        scale_x = image.width / self.session.document["source"]["width"]
                        scale_y = image.height / self.session.document["source"]["height"]
                        box = track["bbox"]
                        crop = image.crop((box[0]*scale_x, box[1]*scale_y, box[2]*scale_x, box[3]*scale_y))
                        self.crop_label.set_image(crop)
                        self._current_image_data["crop"] = crop
                    self._context_original = image
                    self._context_frame_name = name
                    preview_frame = context_frame or next(
                        (frame for frame in getattr(self, "_search_frames", []) if frame["name"] == name), None)
                    self._context_timestamp = (preview_frame["timestamp"] if preview_frame else
                                               track.get("review_frame", {}).get("timestamp", track["start"]))
                    self._context_caption = self.context_caption.cget("text")
                    self.update_final_text_preview()
            except (OSError, ValueError) as error:
                label.set_message(f"Image unavailable: {error}\nYou can still review and edit the text.")
        if self.framed.get() and getattr(self, "_framed_identifier", None) != self.identifier:
            self._framed_identifier = self.identifier
            browser = getattr(self, "_frame_browser", None)
            if browser is not None and browser.window.winfo_exists():
                browser.show_frame()

    def show_original_frame(self, image):
        self.final_text_preview.invalidate()
        self._context_original = image
        self._current_image_paths["context"] = None
        self._current_image_data["context"] = image
        self.context_label.set_image(image)
        self._context_caption = f"Context frame · {self._context_frame_name} (from original video)"
        self.context_caption.configure(text=self._context_caption)

    def update_final_text_preview(self):
        self.final_text_preview.invalidate()
        image = self._context_original
        if image is None:
            return
        self.context_caption.configure(text=self._context_caption)
        self.display_context_image(image)
        if not self.show_final_text.get():
            return
        self.context_caption.configure(text=self._context_caption + " · Rendering final text…")

        def ready(rendered, note):
            self.display_context_image(rendered)
            self.context_caption.configure(text=self._context_caption + " · " + note)

        self.final_text_preview.request(image, self.session.document, self._context_frame_name,
                                        self._context_timestamp, ready, language=self.render_language.get() or None,
                                        labelled=self.labelled.get(), selected_ids=list(self.tree.selection()),
                                        framed=self.framed.get())

    def display_context_image(self, image):
        auto = getattr(self, "auto_merge", None)
        display = auto.annotate(image) if auto else image
        if (self.framed.get() or self.labelled.get()) and not self.show_final_text.get() and self.session:
            from .visual_review_render import annotate_tracks
            display = annotate_tracks(display, self.session.document,
                                           getattr(self, "_context_timestamp", None), self.tree.selection(), framed=self.framed.get(), labelled=self.labelled.get(),
                                           max_position_percent=self.final_text_preview.settings.get("text_motion_max_position_percent", 15.0))
        self._current_image_data["context"] = display
        self.context_label.set_image(display)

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
        def show_original(image):
            nonlocal original
            original = image
            resize()

        if kind == "context":
            from .visual_manual_ui import AddTextTool
            owner = getattr(self, "owner", self)
            name = (getattr(self, "_context_frame_name", None) if owner is self else
                    getattr(self, "_displayed_frame_name", None))
            session = owner.session
            view.add_text_tool = AddTextTool(
                view, owner, lambda: name if owner.session is session else None, image_item,
                on_created=window.destroy, on_loaded=show_original, extension=getattr(self, "extension", None),
                rerun_selection=self.tree.selection if owner is not self else None)
        window.bind("<Escape>", lambda event: window.destroy())
        resize()

    def decide(self, action, advance=True):
        from tkinter import messagebox
        if not self.session or not self.identifier:
            return
        if action == "rejected":
            try:
                if self.rejection_choice([self.identifier]) != "reject":
                    return
            except Exception as error:
                messagebox.showerror("Could not save review", str(error), parent=self.root)
                return
        auto = getattr(self, "auto_merge", None)
        if action == "accepted" and auto and auto.active:
            advance = False
        children = self.tree.get_children()
        index = children.index(self.identifier)
        following = children[index+1] if index+1 < len(children) else None
        identifier = self.identifier
        source = self.editor.get("1.0", "end-1c")
        translation = self.translation_editor.get("1.0", "end-1c")
        language = self.language_var.get()
        translation_changed = translation.strip() != self._editor_values[1].strip()
        auto_translate = self.should_trigger_translation(action, source, language, translation_changed)
        try:
            if auto_translate:
                self.ensure_save_worker()
            self.session.decide_editors(identifier, action, source, translation, language,
                                        auto_translate=auto_translate,
                                        translation_edited=translation_changed,
                                        **self.current_translation_provenance(identifier, source, language))
            self._translation_busy = (self._retranslation_future is not None or
                                      any(track.get("_translation_request") for track in self.session.document["tracks"]))
        except Exception as error:
            messagebox.showerror("Could not save review", str(error), parent=self.root)
            return
        self._pending_inclusion = None
        held = set(getattr(self, "_manual_merge_ids", ()))
        held.discard(identifier)
        self._manual_merge_ids = held
        self.refresh_after_decision([key for key, _ in self.session.undo_stack[-1]],
                                    preferred=following if advance else identifier)
        verb = "Queued" if self.session.save_queue else "Saved"
        detail = " Source edit and translation queued." if auto_translate else ""
        self.status.set(f"{verb} {identifier}: {action}.{detail} Backup: {self.session.backup_path.name}. " + self.status.get())
        return identifier

    def should_trigger_translation(self, action, source, language, translation_changed, *, identifier=None, baseline=None):
        identifier = identifier or self.identifier
        if (action != "accepted" or translation_changed or not self.session or
                not identifier or not self.session.document.get("target_language")):
            return False
        baseline = baseline if baseline is not None else getattr(self, "_editor_values", ("", "", ""))
        source_changed = (source.strip() != baseline[0].strip() or language != baseline[2])
        if not source_changed or language == self.session.document.get("target_language"):
            return False
        from tkinter import messagebox
        return messagebox.askyesno(
            "Translate before saving?", "Trigger translation before saving?", parent=self.root)

    def save_and_apply_to_similar(self):
        if not self.session or not self.identifier or self._opening_check:
            return
        identifier = self.decide("accepted", advance=False)
        if identifier is None:
            return
        current = getattr(self, "_text_similarity", None)
        if current is not None and current.window.winfo_exists():
            current.window.destroy()
        self.open_similar_texts(identifier=identifier)

    def reject_and_apply_to_similar(self):
        if not self.session or not self.identifier or self._opening_check:
            return
        identifier = self.decide("rejected", advance=False)
        if identifier is None:
            return
        current = getattr(self, "_text_similarity", None)
        if current is not None and current.window.winfo_exists():
            current.window.destroy()
        self.open_similar_texts(identifier=identifier)

    def accept(self):
        self.decide("accepted")

    def reject(self):
        self.decide("rejected")

    def undo(self):
        self.move_history()

    def redo(self):
        self.move_history(redo=True)

    def move_history(self, *, redo=False):
        from tkinter import messagebox

        session = self.session
        if not session or not self.discard_allowed():
            return

        def apply():
            if self.session is not session or not self.discard_allowed():
                return
            saver = session.save_queue
            if getattr(session, "store", None) is not None and saver and (saver.pending or not saver.events.empty()):
                # Apply older completion events before replacing the document
                # with the restored snapshot.
                self._after_saves = apply
                return
            try:
                identifier = session.redo() if redo else session.undo()
                if identifier is None:
                    self.status.set("Nothing to redo." if redo else "Nothing to undo.")
                    return
                preferred = self.identifier if identifier.startswith("__visual_review_") else identifier
                self.refresh_list(preferred=preferred, force=True, filters_changed=True)
                self.status.set("Redid review action." if redo else "Undid review action.")
            except Exception as error:
                messagebox.showerror("Could not redo" if redo else "Could not undo", str(error), parent=self.root)

        if getattr(session, "store", None) is not None:
            if getattr(self, "_after_saves", None) is None:
                self.after_pending_saves(apply)
        else:
            apply()

    def navigate(self, offset):
        if not self.identifier or not self.save_edits_before_navigation():
            return
        items = self.tree.get_children()
        self.identifier = items[max(0,min(len(items)-1,items.index(self.identifier)+offset))]
        self.tree.selection_set(self.identifier)
        self.tree.see(self.identifier)
        self.show_current()

    def current_translation_provenance(self, identifier, source, language):
        pending = getattr(self, '_translation_model_result', None)
        if pending and pending[:4] == (self.session, identifier, source.strip(), language):
            return {'translation_provenance': pending[4]}
        return {}

    def save_edits_before_navigation(self, *, refresh=True):
        """Persist changed editor contents before moving to another item."""
        from tkinter import messagebox
        pending = getattr(self, "_pending_inclusion", None)
        if not self.dirty() and not pending:
            return True
        draft = getattr(self, "_hidden_editor_draft", None)
        if draft and draft["session"] is not self.session:
            draft = None
        identifier = draft["identifier"] if draft else self.identifier or (pending[0] if pending else None)
        if not identifier:
            return True
        try:
            if pending and pending == (identifier, False):
                choice = self.rejection_choice([identifier])
                if choice != "reject":
                    if choice == "hide":
                        self._pending_inclusion = None
                        self.included_var.set(bool(self.session.track(identifier).get("enabled", True)))
                    return False
            self.ensure_save_worker()
            action = "accepted"
            if pending and pending[0] == identifier:
                action = "accepted" if pending[1] else "rejected"
            if draft:
                source, translation, language = draft["source"], draft["translation"], draft["language"]
                baseline = draft["baseline"]
            elif self.identifier:
                source = self.editor.get("1.0", "end-1c")
                translation = self.translation_editor.get("1.0", "end-1c")
                language = self.language_var.get()
                baseline = self._editor_values
            else:
                track = self.session.track(identifier)
                source, translation = track["text"], track.get("translated_text", "")
                language = track.get("language", self.session.document["source_language"])
                baseline = (source, translation, language)
            translation_changed = translation.strip() != baseline[1].strip()
            if draft or not self.identifier:
                auto_translate = self.should_trigger_translation(action, source, language, translation_changed,
                                                                 identifier=identifier, baseline=baseline)
            else:
                auto_translate = self.should_trigger_translation(action, source, language, translation_changed)
            self.session.decide_editors(
                identifier, action, source, translation, language,
                auto_translate=auto_translate,
                preserve_rejection=not (pending and pending[0] == identifier),
                translation_edited=translation_changed,
                **self.current_translation_provenance(identifier, source, language))
        except Exception as error:
            from tkinter import messagebox
            messagebox.showerror("Could not save edits", str(error) or f"The pending element {identifier} is no longer available.", parent=self.root)
            return False
        self._pending_inclusion = None
        self._hidden_editor_draft = None
        self._editor_values = (source, translation, language)
        message = (f"Queued source edit and translation for {identifier}." if auto_translate else
                   f"Saved edits for {identifier} before navigation.")
        self.status.set(message + " " + self.status.get())
        if refresh and (getattr(self, "_family_refresh_pending", False) or
                        (self.filter_var.get() == "Needs review" and not needs_review(self.session.track(identifier)))):
            self.refresh_after_decision([identifier], preferred=self.identifier)
        if self.identifier and self.tree.exists(self.identifier):
            self.tree.see(self.identifier)
        browser = self._frame_browser
        if browser is not None and browser.window.winfo_exists():
            browser.reveal_selection()
        return True

    def close(self):
        if getattr(self, "_exporting_review", False):
            return
        if getattr(self, "auto_merge", None) and self.auto_merge.active:
            self.auto_merge.cancel()
            if self.auto_merge.active:
                return
        if self.discard_allowed():
            self.after_pending_saves(self._save_workspace_and_close)

    def _save_workspace_and_close(self):
        from .visual_review_workspace import save
        try:
            save(self)
        except Exception as error:
            from tkinter import messagebox
            messagebox.showerror("Could not save review workspace", str(error), parent=self.root)
            return
        self.after_pending_saves(self._finish_close)

    def _finish_close(self):
        sessions = [session for session in getattr(self, "_sessions", []) if getattr(session, "store", None) is not None]
        if sessions:
            import queue
            import threading
            import tkinter as tk
            from tkinter import messagebox

            self._exporting_review = True
            self.save_status.set("Exporting compressed visual JSON…")
            progress = tk.Toplevel(self.root)
            progress.withdraw()
            progress.title("Saving visual review")
            progress.transient(self.root)
            progress.configure(background="#ffff00")
            tk.Label(progress, text="Exporting compressed visual JSON…\nPlease do not force-close the program.",
                     background="#ffff00", foreground="#000000", padx=25, pady=20).pack(fill="both", expand=True)
            progress.protocol("WM_DELETE_WINDOW", lambda: None)
            progress.update_idletasks()
            x = (progress.winfo_screenwidth() - progress.winfo_reqwidth()) // 2
            y = (progress.winfo_screenheight() - progress.winfo_reqheight()) // 2
            progress.geometry(f"+{max(0, x)}+{max(0, y)}")
            progress.deiconify()
            progress.grab_set()
            results = queue.Queue()

            def export():
                try:
                    for session in sessions:
                        if session.save_queue and (session.save_queue.pending or session.save_queue.error):
                            raise ValueError("Finish pending saves before exporting the review.")
                        path = session.store.export()
                        session.store = None
                        print(f"Saved reviewed visual text: {path}", flush=True)
                except Exception as error:
                    results.put(error)
                else:
                    results.put(None)

            def poll():
                try:
                    error = results.get_nowait()
                except queue.Empty:
                    self.root.after(100, poll)
                    return
                self._exporting_review = False
                progress.destroy()
                if error is not None:
                    self.save_status.set("Export failed. Review changes are retained.")
                    self.save_copy_button.pack(side="right", padx=4)
                    messagebox.showerror("Could not export review", str(error), parent=self.root)
                    return
                self._finish_close()

            threading.Thread(target=export, daemon=True, name="visual-review-export").start()
            self.root.after(100, poll)
            return
        global _review_window_position
        if self._search_refresh_job is not None:
            self.root.after_cancel(self._search_refresh_job)
            self._search_refresh_job = None
        try:
            self.cleanup_backups()
        except OSError as error:
            from tkinter import messagebox
            messagebox.showerror("Could not remove review backup", str(error), parent=self.root)
            return
        for session in getattr(self, "_sessions", []):
            if session.save_queue:
                session.save_queue.shutdown(wait=False)
        self._retranslation_executor.shutdown(wait=False, cancel_futures=True)
        self._closed = True
        if self.root.state() == "normal":
            _review_window_position = (self.root.winfo_rootx(), self.root.winfo_rooty())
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
        self.window.title("Review frames")
        self.window.minsize(900, 600)
        saved_view = getattr(owner, "_frame_review_view", None)
        self._normal_geometry = saved_view["geometry"] if saved_view else "1160x780"
        self.window.geometry(self._normal_geometry)
        if saved_view:
            self.window.state(saved_view["state"])
            self.window.attributes("-fullscreen", saved_view["fullscreen"])
        self.frames = {item["name"]: item for item in frame_index(self.session.document)}
        self.similar_names, self.similar_source = None,None
        self._similar_poll = None
        self._similar_generation = 0
        self._navigation_frame = None
        self.tracks = {track["id"]: track for track in self.session.document["tracks"]}
        self._thumbnails, self._thumbnail_job = {}, None
        self._thumbnail_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="frame-thumbnails")
        self._thumbnail_futures = {}
        self._thumbnail_failed = set()
        self._current_image_paths = {}
        self.window.columnconfigure(0, weight=1)
        self.window.rowconfigure(1, weight=1)
        controls = ttk.Frame(self.window, padding=8)
        controls.grid(row=0, column=0, sticky="ew")
        self.filter = tk.StringVar(value="All frames")
        modes = ttk.Combobox(controls, textvariable=self.filter, state="readonly", width=23,
                            values=["All frames", "Needs review", "No review needed", "All text rejected",
                                    "Contains accepted text", "Overlapping elements"])
        modes.pack(side="left")
        modes.bind("<<ComboboxSelected>>", lambda event: self.refresh(reveal_selection=True))
        from .visual_review_render import FinalTextPreview
        self.final_text_preview = FinalTextPreview(self.window, owner.review_config)
        self.show_final_text = owner.show_final_text
        self.render_language = owner.render_language
        self.hide_similar = owner.hide_similar
        self.hide_children_box = ttk.Checkbutton(controls, text="Hide children", variable=self.hide_similar,
                                                 command=owner.toggle_hide_similar)
        self.hide_children_box.pack(side="right", padx=8)
        self.family_filter = None
        self.family_filter_controls = ttk.Frame(controls)
        self.family_filter_label = ttk.Label(
            self.family_filter_controls, text="", background="#fff176", foreground="#000000", padding=(4, 1))
        self.family_separator = ttk.Label(self.family_filter_controls, text=" | ")
        self.clear_family_button = ttk.Button(self.family_filter_controls, text="Clear", command=self.clear_family_filter)
        self.element_filter = None
        self.element_filter_include_hidden = False
        self.element_filter_controls = ttk.Frame(controls)
        self.element_filter_label = ttk.Label(self.element_filter_controls, text="", background="#fff176",
                                              foreground="#000000", padding=(4, 1))
        self.element_filter_label.pack(side="left")
        ttk.Button(self.element_filter_controls, text="Clear", command=self.clear_element_filter).pack(side="left", padx=(5, 0))
        ttk.Label(controls, text="Search frame / text:").pack(side="left", padx=8)
        self.search = tk.StringVar()
        self._search_refresh_job = None
        search_line = ttk.Frame(controls)
        search_line.pack(side="left", fill="x", expand=True)
        search_line.columnconfigure(0, weight=1)
        ttk.Entry(search_line, textvariable=self.search).grid(row=0, column=0, sticky="ew")
        ttk.Button(search_line, text="×", width=2, command=lambda: self.search.set("")).grid(
            row=0, column=1, padx=(3, 0))
        self.search.trace_add("write", lambda *args: self.schedule_search_refresh())
        self.count = SelectableLabel(controls)
        self.count.pack(side="right", padx=8)
        self.similar_only = tk.BooleanVar(value=False)
        self.similar_switch = ttk.Checkbutton(controls,text="Show similar frames",variable=self.similar_only,
                                              command=self.toggle_similar,state="disabled")
        self.similar_switch.pack(side="right",padx=8)
        self.similar_caption = SelectableLabel(controls,text="",wraplength=1000)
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
        self.tree = ttk.Treeview(left, columns=("name", "family", "time", "total", "pending"),
                                 show="tree headings", selectmode="extended", style=style)
        self.tree.tag_configure("accepted", foreground="#000000", background=REVIEW_OK_BACKGROUND)
        self.tree.tag_configure("excluded", foreground="#000000", background=REVIEW_EMPTY_BACKGROUND)
        self.tree.tag_configure("copy-source", foreground="#000000", background=COPY_SOURCE_BACKGROUND)
        from tkinter import font as tkfont
        self.parent_font = tkfont.Font(self.window, font=ttk.Style(self.window).lookup(style, "font") or "TkDefaultFont")
        self.parent_font.configure(weight="bold")
        self.tree.tag_configure("parent", font=self.parent_font)
        bind_table_range_selection(self.tree)
        self.tree.heading("#0", text="Image")
        self.tree.column("#0", width=96, stretch=False)
        for column, title, width in (("name", "Frame", 135), ("family", "Family", 115), ("time", "Timestamp", 100),
                                      ("total", "Texts", 45), ("pending", "Unresolved", 75)):
            self.tree.heading(column, text=title)
            self.tree.column(column, width=width, stretch=column == "name")
        self.tree.grid(row=0, column=0, sticky="nsew")
        scroll = ttk.Scrollbar(left, orient="vertical", command=self.tree.yview)
        scroll.grid(row=0, column=1, sticky="ns")
        from .visual_family_dividers import FamilyDividers
        self.family_dividers = FamilyDividers(self.tree)
        def scrolled(first, last):
            scroll.set(first, last)
            self.schedule_thumbnails()
            self.family_dividers.schedule()
        self.tree.configure(yscrollcommand=scrolled)
        self._preview_after = None
        self.window.bind("<Destroy>", self._frame_window_destroyed, add="+")
        self.tree.bind("<<TreeviewSelect>>", self.schedule_frame_preview)
        self.tree.bind("<ButtonRelease-1>", self.show_clicked_frame)
        self.tree.bind("<Double-Button-1>", self.return_to_texts)
        self.tree.bind("<Configure>", lambda event: self.schedule_thumbnails())
        self.tree.bind("<Control-a>", self.select_all)
        self.family_menu = tk.Menu(self.tree, tearoff=False)
        self.family_menu.add_command(label="Declare children", command=self.declare_children)
        self.family_menu.add_command(label="Cancel family selection", command=self.cancel_family_selection)
        self.copy_menu = tk.Menu(self.tree, tearoff=False)
        self.copy_menu.add_command(label="Copy", command=self.copy_to_selected_frames)
        self.copy_menu.add_command(label="Cancel", command=self.cancel_copy_mode)
        self.frame_menu = tk.Menu(self.tree, tearoff=False)
        self.build_frame_menu()
        self.tree.bind("<Button-3>", self.context_menu)
        right.columnconfigure(0, weight=1)
        right.rowconfigure(1, weight=1)
        self.caption = SelectableLabel(right, text="Select a frame", wraplength=600, padding=8)
        self.caption.grid(row=0, column=0, sticky="ew")
        from .visual_review_preview import ImagePreview
        self.preview = ImagePreview(right, width=720, height=540, text="No frame selected")
        self.preview.grid(row=1, column=0, sticky="nsew")
        from .visual_manual_ui import AddTextTool
        self.add_text_tool = AddTextTool(self.preview, owner, lambda: getattr(self, "_displayed_frame_name", None),
                                       on_loaded=self.show_original_frame, rerun_selection=self.tree.selection)
        self.preview.bind("<Double-Button-1>", lambda event: ReviewWindow.open_image(self, "context"))
        render_controls = ttk.Frame(right, padding=(8, 0, 8, 0))
        render_controls.grid(row=2, column=0, sticky="ew")
        self.show_final_text_box = ttk.Checkbutton(render_controls, text="Render text", variable=self.show_final_text,
                                                  command=owner.toggle_show_final_text)
        self.show_final_text_box.pack(side="right", anchor="n")
        self.render_language_box = ttk.Combobox(render_controls, textvariable=self.render_language,
                                               values=preview_languages(self.session.document), state="readonly", width=9)
        self.render_language_box.bind("<<ComboboxSelected>>", owner.change_render_language)
        self.labelled_box = ttk.Checkbutton(render_controls, text="Labelled", variable=owner.labelled,
                                           command=owner.toggle_labelled)
        self.labelled_box.pack(side="right", padx=(0, 6), anchor="n")
        self.framed_box = ttk.Checkbutton(render_controls, text="Framed", variable=owner.framed,
                                         command=owner.toggle_framed)
        self.framed_box.pack(side="right", padx=(0, 6), anchor="n")
        if len(preview_languages(self.session.document)) > 1:
            self.render_language_box.pack(side="right", before=self.labelled_box, padx=(0, 8), anchor="n")
        self.note = SelectableLabel(right, wraplength=600, padding=8,
            text="Rejecting a frame disables its text tracks for their entire saved durations, including adjacent frames. Double-click the image to enlarge it.")
        self.note.grid(row=3, column=0, sticky="ew")
        buttons = ttk.Frame(self.window, padding=8)
        buttons.grid(row=2, column=0, sticky="ew")
        self.copy_source = None
        self.family_parent = None
        self._copy_busy = False
        self.video_preview_button = ttk.Button(buttons, text="▶ Video preview…", command=self.open_video_preview)
        self.video_preview_button.pack(side="left", padx=(0, 8))
        self.regroup_button = ttk.Button(buttons, text="Regroup families…", command=self.open_regroup)
        self.regroup_button.pack(side="left")
        self.copy_button = ttk.Button(buttons, text="Copy to selected frames", command=self.copy_to_selected_frames)
        self.cancel_copy_button = ttk.Button(buttons, text="Cancel copy", command=self.cancel_copy_mode)
        from .visual_transfer import MODES, frame_transfer_mode
        self.copy_mode = tk.StringVar(value=MODES[frame_transfer_mode(self.session.document)])
        self.copy_mode_box = ttk.Combobox(buttons, textvariable=self.copy_mode,
                                         values=list(MODES.values()), state="readonly", width=75)
        self.copy_mode_box.bind("<<ComboboxSelected>>", self.copy_mode_changed)
        self.declare_children_button = ttk.Button(buttons, text="Declare children", command=self.declare_children)
        self.cancel_family_button = ttk.Button(buttons, text="Cancel family selection",
                                               command=self.cancel_family_selection)
        import tkinter.font as tkfont
        self.copy_font = tkfont.nametofont("TkDefaultFont").copy()
        self.copy_font.configure(weight="bold")
        self.copy_notice = tk.Label(self.window,
            text='Copy mode: select frames and click "Copy to selected frames."',
            foreground="black", background="#fff176", font=self.copy_font, padx=10, pady=8)
        self.family_notice = tk.Label(self.window, foreground="black", background=REVIEW_OK_BACKGROUND,
                                      font=self.copy_font, padx=10, pady=8)
        from .visual_extension import ExtensionMode
        self.extension = ExtensionMode(self, buttons)
        self.add_text_tool.extension = self.extension
        ttk.Button(buttons, text="Close", command=self.close).pack(side="right")
        if getattr(self.session, "store", None) is not None:
            ttk.Button(buttons, text="Redo", command=owner.redo).pack(side="right", padx=(0, 8))
        self.undo_button = ttk.Button(buttons, text="Undo", command=owner.undo)
        self.undo_button.pack(side="right", padx=(0, 8))
        self.window.bind("<Destroy>", self.destroyed, add="+")
        self.window.bind("<Configure>", self.remember_view, add="+")
        self.window.protocol("WM_DELETE_WINDOW", self.close)
        self.window.bind("<Escape>", self.cancel_active_mode)
        self.refresh()

    def remember_view(self, event=None):
        if event is not None and event.widget is not self.window:
            return
        state = self.window.state()
        if state not in ("normal", "zoomed"):
            return  # Minimizing must not replace the last usable window state.
        fullscreen = bool(self.window.attributes("-fullscreen"))
        if state == "normal" and not fullscreen:
            geometry = self.window.geometry()
            if self.window.winfo_width() > 1 and self.window.winfo_height() > 1:
                self._normal_geometry = geometry
        self.owner._frame_review_view = {"geometry": self._normal_geometry,
                                         "state": state, "fullscreen": fullscreen}

    def open_video_preview(self):
        from tkinter import messagebox
        from .visual_video_preview import VideoPreviewDialog

        if not self.tree.selection():
            self.owner.status.set("Select one or more frames to preview.")
            return
        previous = getattr(self, "_video_preview", None)
        if previous is not None and not previous.closed:
            previous.window.destroy()
        try:
            self._video_preview = VideoPreviewDialog(self)
        except (KeyError, ValueError) as error:
            messagebox.showerror("Cannot preview video", str(error), parent=self.window)

    def close(self):
        self.cancel_frame_preview()
        self.remember_view()
        self.window.destroy()

    def cancel_active_mode(self, event=None):
        # Already-submitted transfers retain their normal completion handling.
        if self._copy_busy:
            return "break"
        if getattr(self, "extension", None) and self.extension.source is not None:
            self.extension.cancel()
            return "break"
        if self.copy_source is not None:
            self.cancel_copy_mode()
            self.owner.status.set("Frame copy cancelled.")
        elif self.family_parent is not None:
            self.cancel_family_selection()
            self.owner.status.set("Family selection cancelled.")
        elif self.similar_only.get():
            self.similar_only.set(False)
            self.toggle_similar()
        elif self.family_filter is not None:
            self.clear_family_filter()
        elif self.element_filter is not None:
            self.clear_element_filter()
        return "break"

    def start_copy_mode(self):
        if getattr(self, "extension", None):
            self.extension.cancel()
        from .visual_transfer import MODES, frame_transfer_mode, frames_for_transfer, frame_regions, region_matching_settings
        if self._copy_busy or not self.owner.discard_allowed():
            return
        name = self.tree.focus()
        source = next((frame for frame in frames_for_transfer(self.session.document)
                       if frame["name"] == name), None)
        if source is None:
            return
        self.cancel_family_selection()
        self.owner.show_current()
        self.copy_source = (self.session, name, frame_regions(self.session.document, source),
                            copy.deepcopy(region_matching_settings(self.session.document)))
        self.regroup_button.pack_forget()
        self.copy_notice.configure(text=f'Copy mode: select frames and click "Copy to selected frames."\nSource frame: {name}')
        self.copy_notice.grid(row=3, column=0, sticky="ew", padx=8, pady=(0, 8))
        self.copy_button.pack(side="left", padx=(0, 8))
        self.cancel_copy_button.pack(side="left", after=self.copy_button, padx=(0, 8))
        self.copy_mode.set(MODES[frame_transfer_mode(self.session.document)])
        self.copy_mode_box.pack(side="left", after=self.cancel_copy_button, padx=(0, 8))
        self.refresh_frame_tags()
        self.owner.status.set(f"Copy source: {name}. Select destination frames, then click Copy to selected frames.")

    def cancel_copy_mode(self):
        if self._copy_busy:
            return
        self.copy_source = None
        self.copy_notice.grid_remove()
        self.copy_button.pack_forget()
        self.cancel_copy_button.pack_forget()
        self.copy_mode_box.pack_forget()
        self.regroup_button.pack(side="left")
        self.refresh_frame_tags()

    def open_regroup(self):
        if self.copy_source is not None or self._copy_busy or not self.owner.save_edits_before_navigation():
            return
        self.cancel_family_selection()
        from .visual_regroup_ui import RegroupDialog
        RegroupDialog(self)

    def copy_mode_changed(self, event=None):
        from tkinter import messagebox
        from .visual_transfer import MODES, frame_transfer_mode
        if self.copy_source is None or self._copy_busy:
            return
        session = self.copy_source[0]
        if session is not self.owner.session:
            self.cancel_copy_mode()
            return
        try:
            mode = next(key for key, label in MODES.items() if label == self.copy_mode.get())
            session.save_transfer_mode(mode)
        except Exception as error:
            self.copy_mode.set(MODES[frame_transfer_mode(session.document)])
            messagebox.showerror("Could not save copy mode", str(error), parent=self.window)

    def refresh_frame_tags(self):
        """Keep the frozen copy source visible as selection/focus moves elsewhere."""
        from .visual_frame_similarity import frame_parent_map
        child_map, parent_map = frame_parent_map(self.session.document)
        source = self.copy_source
        source_name = source[1] if source and source[0] is self.session else None
        family = self.family_parent
        parent_name = family[1] if family and family[0] is self.session else None
        previous = getattr(self, "_frame_tag_values", {})
        current = {}
        for name in self.tree.get_children():
            tracks = [self.tracks[identifier] for identifier in self.frames[name]["track_ids"]]
            accepted = bool(tracks) and all(
                track.get("enabled", True) and track.get("reviewed", False)
                and track.get("review_status", "accepted") == "accepted"
                for track in tracks)
            excluded = not any(track.get("enabled", True) for track in tracks)
            tag = ("copy-source" if name in (source_name, parent_name) else
                   "excluded" if excluded else "accepted" if accepted else "")
            role = (" [child]" if name in child_map else
                    f" [parent · {len(parent_map[name])} children]" if name in parent_map else "")
            marker = " [COPY SOURCE]" if name == source_name else " [FAMILY PARENT]" if name == parent_name else ""
            value = (tag, role, marker)
            current[name] = value
            if previous.get(name) != value:
                tags = (tag,) if tag else ()
                if name in parent_map:
                    tags += ("parent",)
                self.tree.item(name, tags=tags)
                self.tree.set(name, "name", Path(name).stem + role + marker)
        self._frame_tag_values = current
        if getattr(self, "family_dividers", None):
            self.family_dividers.set_families(child_map)

    def start_family_selection(self):
        if self._copy_busy or not self.owner.discard_allowed():
            return
        if getattr(self, "extension", None):
            self.extension.cancel()
        name = self.tree.focus()
        if name not in self.frames:
            return
        self.cancel_copy_mode()
        self.owner.show_current()
        self.family_parent = (self.session, name)
        self.video_preview_button.pack_forget()
        self.regroup_button.pack_forget()
        self.family_notice.configure(text=f"Family selection: select child frames, then click Declare children.\nParent frame: {name}")
        self.family_notice.grid(row=3, column=0, sticky="ew", padx=8, pady=(0, 8))
        self.declare_children_button.pack(side="left", padx=(0, 8))
        self.cancel_family_button.pack(side="left", after=self.declare_children_button, padx=(0, 8))
        self.refresh_frame_tags()

    def cancel_family_selection(self):
        self.family_parent = None
        self.family_notice.grid_remove()
        self.declare_children_button.pack_forget()
        self.cancel_family_button.pack_forget()
        if self.copy_source is None and not self._copy_busy:
            self.regroup_button.pack(side="left")
        self.video_preview_button.pack_forget()
        siblings = self.video_preview_button.master.pack_slaves()
        self.video_preview_button.pack(side="left", padx=(0, 8),
                                       **({"before": siblings[0]} if siblings else {}))
        self.refresh_frame_tags()

    def declare_children(self):
        from tkinter import messagebox
        if self.family_parent is None or self._copy_busy or not self.owner.discard_allowed():
            return
        session, parent = self.family_parent
        if session is not self.owner.session:
            self.cancel_family_selection()
            return
        selected = [name for name in self.tree.selection() if name != parent]
        if not selected:
            self.family_notice.configure(text=f"Select at least one child frame, then click Declare children.\nParent frame: {parent}")
            return
        try:
            self.owner.ensure_save_worker()
        except Exception as error:
            messagebox.showerror("Could not declare children", str(error), parent=self.window)
            return
        self._copy_busy = True
        self.declare_children_button.configure(state="disabled")
        self.cancel_family_button.configure(state="disabled")
        self.family_menu.entryconfigure("Declare children", state="disabled")
        self.family_menu.entryconfigure("Cancel family selection", state="disabled")
        self.family_notice.configure(text=f"Preparing children for {parent} in the background…")
        self.owner.status.set(f"Preparing family for {parent}…")

        def completed(count, error):
            self._copy_busy = False
            exists = self.window.winfo_exists()
            if exists:
                self.declare_children_button.configure(state="normal")
                self.cancel_family_button.configure(state="normal")
                self.family_menu.entryconfigure("Declare children", state="normal")
                self.family_menu.entryconfigure("Cancel family selection", state="normal")
            if error is not None:
                if exists:
                    self.family_notice.configure(text=f"Family preparation failed; your selection was kept.\nParent frame: {parent}")
                    messagebox.showerror("Could not declare children", str(error), parent=self.window)
                return
            if exists:
                self.cancel_family_selection()
            # Keep text typed while the worker ran. A full list refresh would
            # call show_current and replace those newer, unsaved editor values.
            if self.owner.dirty() or getattr(self.owner, "_pending_inclusion", None):
                self.owner._family_refresh_pending = True
                if exists:
                    self.refresh(reveal_selection=False)
            else:
                self.owner.refresh_list(force=True)
                if exists and self.tree.exists(parent):
                    self.tree.selection_set(parent)
                    self.tree.focus(parent)
                    self.tree.see(parent)
                    self.show_frame()
            self.owner.status.set(f"Declared {count} children for {parent}; propagated parent attributes to matching text tracks.")

        self.owner.declare_frame_children_async(parent, selected, completed)

    def copy_to_selected_frames(self):
        from tkinter import messagebox
        from .visual_transfer import MODES, frames_for_transfer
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
        try:
            mode = next(key for key, label in MODES.items() if label == self.copy_mode.get())
            session.save_transfer_mode(mode)
        except Exception as error:
            messagebox.showerror("Could not save copy mode", str(error), parent=self.window)
            return
        self._copy_frame_batch(session, source_name, sources, frames, mode, matching)

    def copy_to_family(self):
        from .visual_frame_similarity import frame_family_map
        from .visual_transfer import frames_for_transfer, frame_regions, region_matching_settings
        if self._copy_busy or not self.owner.discard_allowed():
            return
        session = self.session
        name = self.tree.focus()
        families = frame_family_map(session.document)
        family = families.get(name)
        if family is None:
            self.owner.status.set("The selected frame has no family.")
            return
        self.owner.search_frame_membership()
        all_frames = frames_for_transfer(session.document, names={name for name, member_family in families.items()
                                                                 if member_family == family},
                                         inventory=self.owner._search_frames)
        source = next((frame for frame in all_frames if frame["name"] == name), None)
        frames = [frame for frame in all_frames
                  if frame["name"] != name and families.get(frame["name"]) == family]
        if source is None or not frames:
            return
        self.cancel_copy_mode()
        self.cancel_family_selection()
        self.owner.show_current()
        sources = frame_regions(session.document, source)
        matching = copy.deepcopy(region_matching_settings(session.document))
        self._copy_frame_batch(session, name, sources, frames, "replace_layout", matching, direct=True)

    def _copy_frame_batch(self, session, source_name, sources, frames, mode, matching, *, direct=False):
        from tkinter import messagebox
        if mode == "replace_layout":
            from .visual_transfer import frame_regions, frame_with_active_tracks
            self.owner.search_frame_membership()
            source_frame = next((frame for frame in self.owner._search_frames
                                 if frame["name"] == source_name), None)
            if source_frame is not None:
                # Use the same timeline membership as rendering for the source.
                # Keep the user's frozen choices for regions already selected.
                known = {source["id"] for source in sources}
                active_frame = frame_with_active_tracks(session.document, source_frame)
                missing = dict(active_frame, track_ids=[identifier for identifier in active_frame["track_ids"]
                                                        if identifier not in known])
                sources = [*sources, *frame_regions(session.document, missing)]
        self._copy_busy = True
        self.copy_button.configure(state="disabled")
        self.cancel_copy_button.configure(state="disabled")
        self.copy_mode_box.configure(state="disabled")

        def completed(count, error):
            self._copy_busy = False
            if self.window.winfo_exists():
                self.copy_button.configure(state="normal")
                self.cancel_copy_button.configure(state="normal")
                self.copy_mode_box.configure(state="readonly")
            if error is not None:
                messagebox.showerror("Could not copy frame", str(error), parent=self.owner.root)
                return
            if self.window.winfo_exists():
                self.cancel_copy_mode()
            self.owner.refresh_list(force=True)
            destination = "family frames (1:1)" if direct else "selected frames"
            review_status = " Source and destination review marked Done." if mode == "replace_layout" else ""
            self.owner.status.set(f"Copied {source_name} to {len(frames)} {destination}.{review_status} Undo reverses this batch.")

        options = {"direct": True} if direct else {}
        if mode == "replace_layout":
            options["complete_review"] = True
        if self.owner.async_saves:
            self.owner.transfer_frames_async(sources, frames, mode, completed,
                                             allow_ambiguous=True, matching=matching, **options)
        else:
            try:
                count = session.transfer_frames(sources, frames, mode, allow_ambiguous=True, matching=matching, **options)
            except Exception as error:
                completed(None, error)
            else:
                completed(count, None)

    def open_transfer(self):
        if self._copy_busy or self.tree.focus() not in self.frames or not self.owner.discard_allowed():
            return
        self.cancel_copy_mode()
        self.cancel_family_selection()
        self.owner.show_current()
        from .visual_transfer_ui import TransferDialog
        self.transfer_dialog = TransferDialog(self)

    def show_element_frames(self, identifier, *, include_hidden=False):
        self.stop_similar()
        self.similar_only.set(False)
        self.family_filter = None
        self._show_family_filter(None)
        self._navigation_frame = None
        self.element_filter = identifier
        self.element_filter_include_hidden = include_hidden
        self.element_filter_label.configure(text=f"{'Containing' if include_hidden else 'Showing'} element: {identifier}")
        self.element_filter_controls.pack(side="right", anchor="s")
        self.filter.set("All frames")
        self.search.set("")
        self.refresh()

    def clear_element_filter(self, *, refresh=True):
        self.element_filter = None
        self.element_filter_include_hidden = False
        self.element_filter_controls.pack_forget()
        if refresh:
            self.refresh()

    def focus_frame(self, name):
        return self.focus_frames([name])

    def focus_frames(self, names):
        from .visual_transfer import frames_for_transfer
        self.stop_similar()
        self.clear_element_filter(refresh=False)
        self.similar_only.set(False)
        self.family_filter = None
        self._show_family_filter(None)
        names = set(names)
        self._navigation_frames = {frame["name"]: frame for frame in frames_for_transfer(self.session.document)
                                   if frame["name"] in names}
        self._navigation_frame = next(iter(self._navigation_frames.values()), None)
        if self._navigation_frame is None:
            return False
        # Reveal the explicit target without changing the shared Hide children preference.
        self.filter.set("All frames")
        self.search.set("")
        self.refresh()
        selected = [name for name in self.tree.get_children() if name in names]
        if selected:
            self.tree.selection_set(selected)
            self.tree.focus(selected[0])
            self.tree.see(selected[0])
            self.show_frame()
            return True
        return False

    def return_to_texts(self,event):
        self.cancel_frame_preview()
        name = self.tree.identify_row(event.y)
        if not name or not self.owner.discard_allowed():
            return "break"
        self.owner.set_frame_filter(name)
        self.show_text_window()
        return "break"

    def show_text_window(self):
        self.window.lower(self.owner.root)
        self.owner.root.lift()
        self.owner.root.focus_force()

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

    def build_frame_menu(self, unavailable=()):
        """Rebuild each popup so unavailable actions return when the context changes."""
        self.frame_menu.delete(0, "end")
        if 'Accept all text in this frame' not in unavailable:
            self.frame_menu.add_command(label="Accept all text in this frame", command=self.accept)
        if 'Reject all text in this frame' not in unavailable:
            self.frame_menu.add_command(label="Reject all text in this frame", command=self.reject)
        self.frame_menu.add_command(label="Hide all in this frame", command=self.hide_all_in_frames)
        self.frame_menu.add_command(label="Rerun OCR", command=self.rerun_ocr)
        if 'Add frames between selected frames' not in unavailable:
            self.frame_menu.add_command(label="Add frames between selected frames", command=self.add_frames_between)
        if 'Copy -> similar' not in unavailable:
            self.frame_menu.add_command(label="Copy -> similar", command=self.open_transfer)
        if 'Copy -> selected' not in unavailable:
            self.frame_menu.add_command(label="Copy -> selected", command=self.start_copy_mode)
        if 'Copy 1:1 -> family' not in unavailable:
            self.frame_menu.add_command(label="Copy 1:1 -> family", command=self.copy_to_family)
        self.frame_menu.add_separator()
        if 'Set as parent within family' not in unavailable:
            self.frame_menu.add_command(label="Set as parent within family", command=self.set_as_parent)
        if 'Select children for parent' not in unavailable:
            self.frame_menu.add_command(label="Select children for parent", command=self.start_family_selection)
        if 'Release from parent' not in unavailable:
            self.frame_menu.add_command(label="Release from parent", command=self.release_from_parent)
        if 'Release all children' not in unavailable:
            self.frame_menu.add_command(label="Release all children", command=self.release_all_children)
        if 'Unlink parent text' not in unavailable:
            self.frame_menu.add_command(label="Unlink parent text", command=self.unlink_parent_text)
        if 'Jump to parent' not in unavailable:
            self.frame_menu.add_command(label="Jump to parent", command=self.jump_to_parent)
        self.frame_menu.add_separator()
        if 'View frame family' not in unavailable:
            self.frame_menu.add_command(label="View frame family", command=self.view_frame_family)
        if 'View all text elements in frame' not in unavailable:
            self.frame_menu.add_command(label="View all text elements in frame", command=self.view_frame_texts)

    def context_menu(self, event):
        name = self.tree.identify_row(event.y)
        if not name:
            return "break"
        if name not in self.tree.selection():
            self.tree.selection_set(name)
        self.tree.focus(name)
        self.show_frame()
        if getattr(self, "extension", None) and self.extension.source is not None:
            try:
                self.extension.menu.tk_popup(event.x_root, event.y_root)
            finally:
                self.extension.menu.grab_release()
            return "break"
        if self.copy_source is not None:
            state = "disabled" if self._copy_busy else "normal"
            self.copy_menu.entryconfigure("Copy", state=state)
            self.copy_menu.entryconfigure("Cancel", state=state)
            try:
                self.copy_menu.tk_popup(event.x_root, event.y_root)
            finally:
                self.copy_menu.grab_release()
            return "break"
        if self.family_parent is not None:
            try:
                self.family_menu.tk_popup(event.x_root, event.y_root)
            finally:
                self.family_menu.grab_release()
            return "break"
        from .visual_frame_similarity import frame_parent_map
        child_map, parent_map = frame_parent_map(self.session.document)
        availability = {
            "Add frames between selected frames": len(self.tree.selection()) > 1,
            "Unlink parent text": all(selected not in child_map for selected in self.tree.selection()) and any(
                selected in self.session.document.get("processing", {}).get("visual_review", {}).get("former_parents", {})
                for selected in self.tree.selection()),
            "Copy 1:1 -> family": not self._copy_busy and (name in child_map or bool(parent_map.get(name))),
            "Set as parent within family": name in child_map,
            "Release from parent": any(selected in child_map for selected in self.tree.selection()),
            "Release all children": bool(parent_map.get(name)),
            "Jump to parent": name in child_map,
            "View frame family": name in child_map or name in parent_map,
        }
        self.build_frame_menu({label for label, available in availability.items() if not available})
        from .visual_rejection import all_frame_elements_hidden
        unhide = all_frame_elements_hidden(self.session.document, self.tree.selection())
        if unhide:
            self.frame_menu.entryconfigure("Hide all in this frame", command=self.unhide_all_in_frames,
                label="Unhide all elements in selected frames" if len(self.tree.selection()) > 1 else "Unhide all elements in this frame")
        if len(self.tree.selection()) > 1:
            self.frame_menu.entryconfigure("Accept all text in this frame", label="Accept all text in selected frames")
            self.frame_menu.entryconfigure("Reject all text in this frame", label="Reject all text in selected frames")
            if not unhide:
                self.frame_menu.entryconfigure("Hide all in this frame", label="Hide all in selected frames")
            self.frame_menu.entryconfigure("View all text elements in frame", label="View all text elements in selected frames")
        try:
            self.frame_menu.tk_popup(event.x_root,event.y_root)
        finally:
            self.frame_menu.grab_release()
        return "break"

    def jump_to_parent(self):
        from .visual_frame_similarity import frame_parent_map
        parent = frame_parent_map(self.session.document)[0].get(self.tree.focus())
        if parent is None:
            return
        if not self.tree.exists(parent):
            # Normal explicit navigation clears scopes that conceal the target.
            self.focus_frame(parent)
            return
        self.tree.selection_set(parent)
        self.tree.focus(parent)
        self.tree.see(parent)
        self.show_frame()
        self.schedule_thumbnails()

    def set_as_parent(self):
        name = self.tree.focus()
        if self.session.set_frame_parent(name):
            self.owner.refresh_list(force=True)
            self.refresh()

    def release_from_parent(self):
        from tkinter import messagebox
        selected = list(self.tree.selection())
        if not selected or not self.owner.discard_allowed():
            return
        try:
            count = self.session.release_frames_from_parent(selected)
        except Exception as error:
            messagebox.showerror("Could not release frames from parent", str(error), parent=self.window)
            return
        if count:
            self.owner.refresh_list(force=True)
            self.owner.status.set(f"Released {count} selected frames from their parents.")

    def unlink_parent_text(self):
        from tkinter import messagebox
        if not self.owner.discard_allowed():
            return
        try:
            count = self.session.unlink_parent_text(self.tree.selection())
        except Exception as error:
            messagebox.showerror("Could not unlink parent text", str(error), parent=self.window)
            return
        self.owner.refresh_list(force=True)
        self.refresh()
        self.owner.status.set(f"Unlinked parent text: updated {count} text elements.")

    def release_all_children(self):
        name = self.tree.focus()
        from .visual_frame_similarity import frame_parent_map
        _, parents = frame_parent_map(self.session.document)
        children = parents.get(name, [])
        if not children:
            return
        if not confirm_with_scrollable_list(
                self.window, "Release all children",
                f"Release all {len(children)} child frames from {name}?", children,
                confirm_label="Release"):
            return
        if self.session.release_all_frame_children(name):
            self.owner.refresh_list(force=True)
            self.refresh()

    def view_frame_family(self):
        from .visual_frame_similarity import frame_family_map
        name = self.tree.focus()
        family = frame_family_map(self.session.document).get(name)
        if family is None:
            return
        self.owner.clear_selected_frames_filter(refresh=False)
        self.clear_element_filter(refresh=False)
        self.stop_similar()
        self.similar_only.set(False)
        self.family_filter = family
        self._show_family_filter(family)
        self.hide_similar.set(False)
        self.filter.set("All frames")
        self.search.set("")
        self.owner.refresh_list(force=True, filters_changed=True)

    def view_frame_texts(self):
        selected = self.tree.selection()
        if not selected or not self.owner.discard_allowed():
            return
        self.owner.set_selected_frames_filter(selected)
        self.show_text_window()

    def clear_family_filter(self):
        selected_frame = self.tree.focus() or next(iter(self.tree.selection()), None)
        self.family_filter = None
        self._show_family_filter(None)
        self.refresh()
        if selected_frame and self.tree.exists(selected_frame):
            self.tree.see(selected_frame)
            self.schedule_thumbnails()

    def _show_family_filter(self, family):
        if family is None:
            self.family_filter_controls.pack_forget()
            self.family_filter_label.pack_forget()
            self.family_separator.pack_forget()
            self.clear_family_button.pack_forget()
            return
        self.family_filter_label.configure(text=f"Family: {Path(family).stem}")
        for control in (self.family_separator, self.family_filter_label, self.clear_family_button):
            control.pack_forget()
        self.family_filter_controls.pack(side="right", after=self.hide_children_box, anchor="s")
        self.family_separator.pack(side="left", anchor="s")
        self.family_filter_label.pack(side="left", anchor="s")
        self.clear_family_button.pack(side="left", anchor="s", padx=(5, 0))

    def destroyed(self, event):
        if event.widget is self.window:
            self.clear_thumbnail_requests()
            self._thumbnail_executor.shutdown(wait=False, cancel_futures=True)
            if self._search_refresh_job is not None:
                self.window.after_cancel(self._search_refresh_job)
                self._search_refresh_job = None
            self.stop_similar()
        if event.widget is self.window and self._thumbnail_job is not None:
            self.window.after_cancel(self._thumbnail_job)
            self._thumbnail_job = None

    def image_path(self, frame):
        from .visual_review_frames import review_frame_path
        return review_frame_path(self.session, frame)

    def select_all(self, event=None):
        self.tree.selection_set(self.tree.get_children())
        return "break"

    def reveal_selection(self):
        selected = set(self.tree.selection())
        chosen = next((name for name in self.tree.get_children() if name in selected), self.tree.focus())
        if chosen and self.tree.exists(chosen):
            self.tree.see(chosen)

    def schedule_search_refresh(self):
        if self._search_refresh_job is not None:
            self.window.after_cancel(self._search_refresh_job)
        self._search_refresh_job = self.window.after(500, self._run_search_refresh)

    def _run_search_refresh(self):
        self._search_refresh_job = None
        self.refresh()

    def refresh(self, reveal_selection=True):
        if self._search_refresh_job is not None:
            self.window.after_cancel(self._search_refresh_job)
            self._search_refresh_job = None
        self.session = self.owner.session
        from .visual_frame_similarity import frame_parent_map, frame_family_map
        child_frames, _ = frame_parent_map(self.session.document)
        family_map = frame_family_map(self.session.document)
        self.owner.search_frame_membership()
        signature = self.owner._search_frame_signature
        if getattr(self, "_frame_index_signature", None) != signature:
            self._frame_index_signature = signature
            self._indexed_frames = {item["name"]: item for item in frame_index(self.session.document)}
        self.frames = dict(self._indexed_frames)
        navigation_frames = getattr(self, "_navigation_frames", {}) if self._navigation_frame is not None else {}
        self.frames.update(navigation_frames)
        if self._navigation_frame is not None:
            self.frames.setdefault(self._navigation_frame["name"],self._navigation_frame)
        if self.similar_names is not None:
            store = getattr(self.session, "store", None)
            revision = store.revision if store is not None else self.session.fingerprint
            if self._similar_index_fingerprint != revision:
                from .visual_transfer import frames_for_transfer
                self._similar_frames = {frame["name"]:frame for frame in frames_for_transfer(self.session.document)}
                self._similar_index_fingerprint = revision
            self.frames.update({name:self._similar_frames[name] for name in self.similar_names if name in self._similar_frames})
        self.tracks = {track["id"]:track for track in self.session.document["tracks"]}
        for frame in self.frames.values():
            frame["track_ids"] = [identifier for identifier in frame["track_ids"] if identifier in self.tracks]
        selected, focused = self.tree.selection(), self.tree.focus()
        previous_rows = set(self.tree.get_children())
        previous_values = getattr(self, "_frame_row_values", {})
        row_values = {}
        visible_rows = []
        search, mode = self.search.get().casefold(), self.filter.get()
        overlapping = self.owner.overlapping_review_frames()[0] if mode == "Overlapping elements" else None
        element_frames = None
        if self.element_filter is not None:
            from .visual_review_frames import frames_showing_element, frames_containing_element
            matching_frames = frames_containing_element if getattr(self, "element_filter_include_hidden", False) else frames_showing_element
            element_frames = matching_frames(
                self.session.document, list(self.frames.values()), self.element_filter,
                motion_threshold=self.final_text_preview.settings.get("text_motion_distance_percent", 3.0),
                max_position_percent=self.final_text_preview.settings.get("text_motion_max_position_percent", 15.0))
        for name, frame in self.frames.items():
            if element_frames is not None and name not in element_frames:
                continue
            if overlapping is not None and name not in overlapping:
                continue
            if self.similar_names is not None and name not in self.similar_names:
                continue
            if (element_frames is None and self.hide_similar.get() and name in child_frames and
                    (self._navigation_frame is None or self._navigation_frame["name"] != name) and
                    name not in navigation_frames):
                continue
            if self.family_filter is not None and family_map.get(name) != self.family_filter:
                continue
            tracks = [self.tracks[identifier] for identifier in frame["track_ids"]]
            pending = sum(needs_review(track) for track in tracks)
            contains_included = any(track.get("enabled", True) for track in tracks)
            if ((mode == "Needs review" and not pending) or
                    (mode == "No review needed" and pending) or
                    (mode == "All text rejected" and any(track["enabled"] for track in tracks)) or
                    (mode == "Contains accepted text" and not contains_included)):
                continue
            if search and not any(search in value.casefold() for value in
                    [name] + [track.get("translated_text", track["text"]) for track in tracks]):
                continue
            family = family_map.get(name)
            # Store raw identities for comparison; format only changed rows.
            value_key = (family, frame['timestamp'], len(tracks), pending)
            row_values[name] = value_key
            visible_rows.append(name)
            if name not in previous_rows or previous_values.get(name) != value_key:
                values = (Path(name).stem, Path(family).stem if family else "—",
                          frame_timestamp(frame["timestamp"]), len(tracks), pending)
                if name in previous_rows:
                    # Keep the decorated name, selection and thumbnail intact.
                    for column, value in zip(("family", "time", "total", "pending"), values[1:]):
                        self.tree.set(name, column, value)
                else:
                    self.tree.insert("", "end", iid=name, values=values)
        self._frame_row_values = row_values
        removed = previous_rows - set(visible_rows)
        if removed:
            self.tree.delete(*removed)
        # Reorder only when filtering adds/removes rows; ordinary edits leave
        # thousands of existing Treeview items in place.
        if tuple(self.tree.get_children()) != tuple(visible_rows):
            self.tree.set_children("", *visible_rows)
        for name in removed:
            self._thumbnails.pop(name, None)
            future = self._thumbnail_futures.pop(name, None)
            if future is not None:
                future.cancel()
            self._thumbnail_failed.discard(name)
        children = self.tree.get_children()
        self.count.configure(text=f"{len(children)} frames")
        self.refresh_frame_tags()
        retained = [name for name in selected if name in children]
        chosen = nearest_visible_item(focused, self.frames, children)
        if chosen:
            self.tree.selection_set(retained if chosen in retained else [chosen])
            self.tree.focus(chosen)
        self.show_frame()
        if chosen and (reveal_selection or chosen != focused):
            self.reveal_selection()
        self.schedule_thumbnails()
        candidate = getattr(self,"candidate_review",None)
        if candidate is not None and candidate.window.winfo_exists():
            candidate.refresh_states()

    def schedule_thumbnails(self):
        if self._thumbnail_job is None and self.window.winfo_exists():
            self._thumbnail_job = self.window.after(80, self.load_thumbnails)

    def clear_thumbnail_requests(self):
        for future in self._thumbnail_futures.values():
            future.cancel()
        self._thumbnail_futures.clear()
        self._thumbnail_failed.clear()

    def load_thumbnails(self):
        from PIL import ImageTk
        from types import SimpleNamespace
        from .visual_review_frames import load_frame_thumbnail
        self._thumbnail_job = None
        if not self.window.winfo_exists():
            return
        visible = []
        # Identify viewport rows, then walk only nearby displayed siblings. This
        # follows filtering/sorting without scanning thousands of frame records.
        for y in range(0, self.tree.winfo_height(), 20):
            name = self.tree.identify_row(y)
            if name and name not in visible:
                visible.append(name)
        requested = visible[:]
        if visible:
            above, below = visible[0], visible[-1]
            for _ in range(15):
                above = self.tree.prev(above) if above else ""
                below = self.tree.next(below) if below else ""
                requested.extend(name for name in (above, below) if name)
        retained = set(requested)
        for name in set(self._thumbnails)-retained:
            if self.tree.exists(name):
                self.tree.item(name, image="")
            del self._thumbnails[name]
        for name, future in list(self._thumbnail_futures.items()):
            # Requeue waiting work in current viewport priority order. A running
            # decode stays off Tk; results outside the new buffer are discarded.
            if name not in retained:
                future.cancel()
                del self._thumbnail_futures[name]
            elif not future.done() and future.cancel():
                del self._thumbnail_futures[name]
        self._thumbnail_failed.intersection_update(retained)
        for name in requested:
            future = self._thumbnail_futures.get(name)
            if future is None or not future.done():
                continue
            try:
                image = future.result()
                self._thumbnails[name] = ImageTk.PhotoImage(image, master=self.window)
                self.tree.item(name, image=self._thumbnails[name])
            except Exception:
                self._thumbnail_failed.add(name)
            del self._thumbnail_futures[name]
        # Workers use a frozen source description and never access Tk widgets.
        snapshot = SimpleNamespace(path=self.session.path, review_directory=self.session.review_directory,
                                   document={"source": copy.deepcopy(self.session.document["source"]),
                                             "processing": {"ocr_save_review_frames": self.session.document.get(
                                                 "processing", {}).get("ocr_save_review_frames", "all")}})
        for name in requested:
            if name in self._thumbnails or name in self._thumbnail_futures or name in self._thumbnail_failed:
                continue
            self._thumbnail_futures[name] = self._thumbnail_executor.submit(
                load_frame_thumbnail, snapshot, copy.deepcopy(self.frames[name]))
        if self._thumbnail_futures:
            self.schedule_thumbnails()

    def _frame_window_destroyed(self, event):
        if event.widget is self.window:
            self.cancel_frame_preview()

    def cancel_frame_preview(self):
        if self._preview_after is not None:
            self.window.after_cancel(self._preview_after)
            self._preview_after = None

    def schedule_frame_preview(self, event=None, *, name=None):
        # Image loading and rendering can block the UI long enough to prevent a
        # second click from arriving within the system's double-click interval.
        self.cancel_frame_preview()
        self.similar_switch.configure(state="normal" if self.similar_only.get() or len(self.tree.selection()) == 1 else "disabled")
        def display():
            self._preview_after = None
            if self.window.winfo_exists() and (name is None or self.tree.exists(name)):
                self.show_frame(frame_name=name)
        self._preview_after = self.window.after(500, display)

    def show_clicked_frame(self, event):
        name = self.tree.identify_row(event.y)
        if name in self.frames:
            # Keep the selection anchor while previewing the clicked row.
            self.schedule_frame_preview(name=name)

    def show_original_frame(self, image):
        self.final_text_preview.invalidate()
        self._current_image_paths["context"] = None
        self._current_image_data["context"] = image
        self.preview.set_image(image)

    def show_frame(self, event=None, *, frame_name=None):
        from PIL import Image, ImageTk
        self.final_text_preview.invalidate()
        self._current_image_data = {}
        self.similar_switch.configure(state="normal" if self.similar_only.get() or len(self.tree.selection()) == 1 else "disabled")
        name = self.tree.focus() if frame_name is None else frame_name
        self._displayed_frame_name = name
        if name not in self.frames or not self.tree.get_children():
            self.caption.configure(text="No frames in this view")
            self.preview.set_message("No frame selected")
            self._current_image_paths = {}
            return
        frame = self.frames[name]
        tracks = [self.tracks[identifier] for identifier in frame["track_ids"]]
        from .visual_frame_similarity import frame_parent_map
        child_frames, parent_frames = frame_parent_map(self.session.document)
        role = (f" · child of {child_frames[name]}" if name in child_frames else
                f" · parent of {len(parent_frames[name])} children" if name in parent_frames else "")
        from .visual_frame_text import current_frame_lengths
        lengths = current_frame_lengths(tracks, timestamp=frame["timestamp"])
        self.caption.configure(text=f"{name}{role} · {frame['timestamp']:.2f}s · {len(tracks)} text tracks · "
                               f"{sum(needs_review(track) for track in tracks)} unresolved · "
                               f"source {lengths['source_text_length']} / current translation {lengths['translation_text_length']} chars")
        path = self.image_path(frame)
        self._current_image_paths = {"context": path}
        try:
            from .visual_transfer_ui import frame_image
            image = frame_image(self.session,frame)
            caption = self.caption.cget("text")

            def display(image, note=""):
                if (self.owner.framed.get() or self.owner.labelled.get()) and not self.show_final_text.get():
                    from .visual_review_render import annotate_tracks
                    image = annotate_tracks(image, self.session.document, frame["timestamp"], framed=self.owner.framed.get(), labelled=self.owner.labelled.get(),
                        max_position_percent=self.final_text_preview.settings.get("text_motion_max_position_percent", 15.0))
                self._current_image_data["context"] = image
                self.preview.set_image(image)
                self.caption.configure(text=caption + ("\n" + note if note else ""))

            display(image)
            if self.show_final_text.get():
                self.caption.configure(text=caption + "\nRendering final text…")
                self.final_text_preview.request(image, self.session.document, name, frame["timestamp"], display,
                                                language=self.render_language.get() or None,
                                                labelled=self.owner.labelled.get(),
                                                frame_all=self.owner.framed.get())
        except (OSError, ValueError) as error:
            self.preview.set_message(str(error))

    def accept(self):
        from tkinter import messagebox
        selected = self.tree.selection()
        if not selected or self._copy_busy or not self.owner.discard_allowed():
            return
        identifiers = self.owner.selected_frame_track_ids(set(selected))
        if not identifiers:
            return
        try:
            self.session.decide_many(sorted(identifiers), "accepted", "text")
        except Exception as error:
            messagebox.showerror("Could not save review", str(error), parent=self.window)
            return
        self.owner.refresh_list(force=True)

    def rerun_ocr(self):
        from .visual_rerun_ui import rerun_frames
        if not self._copy_busy:
            rerun_frames(self.owner, self.tree.selection(), self.window)

    def add_frames_between(self):
        from .visual_rerun_ui import rerun_frames
        if not self._copy_busy:
            rerun_frames(self.owner, self.tree.selection(), self.window, insert_between=True)

    def hide_all_in_frames(self):
        self._set_all_frame_elements_hidden(True)

    def unhide_all_in_frames(self):
        self._set_all_frame_elements_hidden(False)

    def _set_all_frame_elements_hidden(self, hidden):
        from tkinter import messagebox
        selected = self.tree.selection()
        if not selected or self._copy_busy or not self.owner.discard_allowed():
            return
        try:
            if not hidden:
                self.owner.ensure_save_worker()
            operation = self.session.hide_in_frames if hidden else self.session.unhide_in_frames
            count = operation(
                [track["id"] for track in self.session.document["tracks"]], selected)
        except Exception as error:
            messagebox.showerror("Could not hide frame text" if hidden else "Could not unhide frame text", str(error), parent=self.window)
            return
        self.owner.refresh_list(force=True)
        self.refresh()
        self.owner.status.set(f"{'Hid' if hidden else 'Restored'} {count} text elements in {len(selected)} selected frames.")

    def reject(self):
        from tkinter import messagebox
        from .visual_transfer import frames_for_transfer
        from .visual_rejection import frame_rejection_ids
        selected = self.tree.selection()
        if not selected or self._copy_busy:
            return
        rejection_frames = (frames_with_parent_children(self.session.document, selected)
                            if self.hide_similar.get() else selected)
        available = {frame["name"]: frame for frame in frames_for_transfer(self.session.document)}
        identifiers = frame_rejection_ids(self.session.document, list(available.values()), rejection_frames)
        if not identifiers or not self.owner.discard_allowed():
            return
        try:
            if self.owner.rejection_choice(identifiers, frames=rejection_frames, parent=self.window) != "reject":
                return
            self.session.decide_many(identifiers, "rejected", "text", propagate=False)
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
                              dictionary_check=getattr(args, "dictionary_check", True), async_saves=True, async_loading=True,
                              translation_threads=getattr(args, "translation_threads", 1), use_sqlite=True)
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
