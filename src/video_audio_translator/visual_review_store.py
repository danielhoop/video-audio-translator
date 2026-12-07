"""Durable SQLite workspace for an editable visual document."""

import gzip
import hashlib
import json
import os
import sqlite3
from contextlib import closing
from pathlib import Path


HISTORY_LIMIT = 20
VIEW_SETTINGS = {"show_final_text", "hide_children", "show_details", "render_language",
                 "labelled", "framed", "video_preview", "workspace", "frame_transfer_mode",
                 "frame_transfer_hide_children", "frame_transfer_threshold_percent",
                 "frame_rectangle_threshold_percent", "frame_rectangle_count_threshold_percent"}


def section_changes(before, after, parent=()):
    for key in before.keys() | after.keys():
        if not parent and key == "frame_text_lengths":
            continue
        if parent == ("processing", "visual_review") and key in VIEW_SETTINGS:
            continue
        path = (*parent, key)
        old, new = before.get(key), after.get(key)
        if key in before and key in after and (old is new or old == new):
            continue
        if (path in (("processing",), ("processing", "visual_review"))
                and isinstance(before.get(key, {}), dict) and isinstance(after.get(key, {}), dict)):
            yield from section_changes(before.get(key, {}), after.get(key, {}), path)
        else:
            # An empty list represents absence, even for JSON values that can be null.
            yield path, [old] if key in before else [], [new] if key in after else []


def restore_section(document, path, value):
    container = document
    for key in path[:-1]:
        container[key] = dict(container.get(key, {}))
        container = container[key]
    if value:
        container[path[-1]] = value[0]
    else:
        container.pop(path[-1], None)


def fingerprint(path):
    try:
        with path.open("rb") as stream:
            digest = hashlib.sha256()
            for block in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(block)
            return digest.hexdigest()
    except FileNotFoundError:
        return None


def pack(value):
    data = json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()
    return gzip.compress(data, compresslevel=1, mtime=0)


def unpack(value):
    return json.loads(gzip.decompress(value))


class ReviewStore:
    def __init__(self, path):
        self.path = Path(path)
        self.revision = None
        self.sections = {}
        self.tracks = {}

    @staticmethod
    def path_for(source):
        return source.with_name(source.name + ".review.sqlite")

    def connect(self):
        return closing(sqlite3.connect(self.path.as_uri() + "?mode=rw", uri=True))

    def create(self, source, source_digest, document):
        from .video_translation import visual_sidecar

        destination = source if source.name.lower().endswith(".json.gz") else visual_sidecar(source, ".json.gz")
        if destination != source and destination.exists():
            destination = visual_sidecar(source, ".reviewed.json.gz")
            index = 2
            while destination.exists():
                destination = visual_sidecar(source, f".reviewed-{index}.json.gz")
                index += 1
        with self.path.open("xb"):
            pass
        try:
            with self.connect() as db, db:
                db.execute("BEGIN IMMEDIATE")
                db.execute("CREATE TABLE review (source TEXT, digest TEXT, destination TEXT, revision INTEGER, exported TEXT)")
                db.execute("INSERT INTO review VALUES (?, ?, ?, 0, NULL)", (str(source), source_digest, str(destination)))
                db.execute("CREATE TABLE sections (name TEXT PRIMARY KEY, value BLOB NOT NULL)")
                db.execute("CREATE TABLE tracks (id TEXT PRIMARY KEY, position INTEGER, value BLOB NOT NULL)")
                self.write_rows(db, document)
        except Exception:
            self.path.unlink(missing_ok=True)
            raise
        self.revision = 0
        self.remember(document)

    def info(self, db):
        row = db.execute("SELECT source, digest, destination, revision, exported FROM review").fetchone()
        if row is None:
            raise ValueError(f"Invalid visual review workspace: {self.path}")
        return row

    def read_rows(self, db):
        document = {key: unpack(value) for key, value in db.execute("SELECT name, value FROM sections")}
        document["tracks"] = [unpack(value) for (value,) in db.execute("SELECT value FROM tracks ORDER BY position")]
        return document

    def load(self):
        with self.connect() as db:
            db.execute("BEGIN")
            source, digest, destination, self.revision, exported = self.info(db)
            if exported:
                raise ValueError(f"This workspace was already exported. Open {destination}")
            document = self.read_rows(db)
        self.remember(document)
        return Path(source), digest, document

    def remember(self, document):
        self.sections = {key: value for key, value in document.items() if key != "tracks"}
        self.tracks = {track["id"]: (position, track) for position, track in enumerate(document["tracks"])}

    def write_rows(self, db, document):
        for key in self.sections.keys() - document.keys():
            db.execute("DELETE FROM sections WHERE name = ?", (key,))
        for key, value in document.items():
            if key == "tracks":
                continue
            if key not in self.sections or (self.sections[key] is not value and self.sections[key] != value):
                db.execute("INSERT OR REPLACE INTO sections VALUES (?, ?)", (key, pack(value)))
        current = set()
        for position, track in enumerate(document["tracks"]):
            identifier = track["id"]
            current.add(identifier)
            old = self.tracks.get(identifier)
            if old is None or (old[1] is not track and old[1] != track):
                db.execute("INSERT OR REPLACE INTO tracks VALUES (?, ?, ?)", (identifier, position, pack(track)))
            elif old[0] != position:
                db.execute("UPDATE tracks SET position = ? WHERE id = ?", (position, identifier))
        db.executemany("DELETE FROM tracks WHERE id = ?", ((key,) for key in self.tracks.keys() - current))

    def check_revision(self, db):
        _, _, _, revision, exported = self.info(db)
        if exported or revision != self.revision:
            raise ValueError(f"Review workspace changed in another window. Reopen {self.path}")

    def history_cursor(self, db):
        # Older recovery databases gain history on the first review action.
        db.execute("CREATE TABLE IF NOT EXISTS history (step INTEGER PRIMARY KEY, changes BLOB NOT NULL)")
        db.execute("CREATE TABLE IF NOT EXISTS history_cursor (step INTEGER NOT NULL)")
        db.execute("INSERT INTO history_cursor SELECT 0 WHERE NOT EXISTS (SELECT 1 FROM history_cursor)")
        return db.execute("SELECT step FROM history_cursor").fetchone()[0]

    def record_history(self, db, document, action):
        tracks = {track["id"]: (position, track) for position, track in enumerate(document["tracks"])}
        track_changes = []
        for identifier in tracks.keys() | self.tracks.keys():
            old_position, old = self.tracks.get(identifier, (None, None))
            new_position, new = tracks.get(identifier, (None, None))
            if old is new or old == new:
                if old_position != new_position:
                    track_changes.append((identifier, old_position, new_position, None, None))
            else:
                track_changes.append((identifier, old_position, new_position, old, new))
        sections = list(section_changes(self.sections, {key: value for key, value in document.items() if key != "tracks"}))
        if not track_changes and not sections:
            return
        cursor = self.history_cursor(db)
        step = self.revision + 1
        db.execute("DELETE FROM history WHERE step > ?", (cursor,))
        db.execute("INSERT INTO history VALUES (?, ?)", (step, pack((action, track_changes, sections))))
        db.execute("UPDATE history_cursor SET step = ?", (step,))
        db.execute("DELETE FROM history WHERE step IN (SELECT step FROM history ORDER BY step DESC LIMIT -1 OFFSET ?)",
                   (HISTORY_LIMIT,))

    def save(self, document, *, action=None):
        with self.connect() as db, db:
            db.execute("BEGIN IMMEDIATE")
            self.check_revision(db)
            if action is not None:
                self.record_history(db, document, action)
            self.write_rows(db, document)
            db.execute("UPDATE review SET revision = revision + 1")
        self.revision += 1
        self.remember(document)

    def move_history(self, *, redo=False):
        from .visual_frame_text import update_frame_text_lengths

        with self.connect() as db, db:
            db.execute("BEGIN IMMEDIATE")
            self.check_revision(db)
            cursor = self.history_cursor(db)
            query = ("SELECT step, changes FROM history WHERE step > ? ORDER BY step LIMIT 1" if redo else
                     "SELECT step, changes FROM history WHERE step <= ? ORDER BY step DESC LIMIT 1")
            row = db.execute(query, (cursor,)).fetchone()
            if row is None:
                return None
            step, changes = row
            action, track_changes, section_edits = unpack(changes)
            tracks = self.tracks.copy()
            for identifier, old_position, new_position, old, new in track_changes:
                position, value = (new_position, new) if redo else (old_position, old)
                if position is None:
                    del tracks[identifier]
                else:
                    tracks[identifier] = (position, value if value is not None else tracks[identifier][1])
            document = dict(self.sections, tracks=[track for _, track in sorted(tracks.values(), key=lambda row: row[0])])
            for path, old, new in section_edits:
                restore_section(document, path, new if redo else old)
            if "frame_text_lengths" in document:
                document = update_frame_text_lengths(document)
            self.write_rows(db, document)
            if not redo:
                step = db.execute("SELECT COALESCE(MAX(step), 0) FROM history WHERE step < ?", (step,)).fetchone()[0]
            db.execute("UPDATE history_cursor SET step = ?", (step,))
            db.execute("UPDATE review SET revision = revision + 1")
        self.revision += 1
        self.remember(document)
        return action, document

    def retarget(self, destination):
        with self.connect() as db, db:
            db.execute("BEGIN IMMEDIATE")
            source, _, _, revision, exported = self.info(db)
            if exported or revision != self.revision or destination.exists():
                raise ValueError("Choose a new export path from the current review workspace.")
            db.execute("UPDATE review SET destination = ?, digest = ?, revision = revision + 1",
                       (str(destination), fingerprint(Path(source))))
        self.revision += 1

    def export(self):
        from .synthesis import publish
        from .video_translation import load_json, stage_json, validate_visual
        from .visual_review_frames import rebase_review_directory

        with self.connect() as db, db:
            db.execute("BEGIN IMMEDIATE")
            source, before, destination, revision, exported = self.info(db)
            source, destination = Path(source), Path(destination)
            if revision != self.revision:
                raise ValueError(f"Review workspace changed in another window. Reopen {self.path}")
            if not exported:
                document = rebase_review_directory(self.read_rows(db), source, destination)
                temporary = stage_json(destination, document, exact_timestamps=True)
                try:
                    validate_visual(load_json(temporary))
                    digest = fingerprint(temporary)
                    current = fingerprint(destination)
                    # Recover if publication finished just before an interrupted SQLite commit.
                    if current != digest:
                        if fingerprint(source) != before or (destination != source and current is not None):
                            raise ValueError(f"The source or export path changed. Review edits remain in {self.path}")
                        if destination != source and os.name == "nt":
                            temporary.rename(destination)  # Windows rename refuses to overwrite.
                        else:
                            publish(temporary, destination, destination == source)
                    if fingerprint(destination) != digest:
                        raise ValueError(f"Could not verify the export. Review edits remain in {self.path}")
                    db.execute("UPDATE review SET exported = ?", (digest,))
                finally:
                    temporary.unlink(missing_ok=True)
            elif fingerprint(destination) != exported:
                raise ValueError(f"The exported JSON changed. Review edits remain in {self.path}")
        self.path.unlink()
        return destination
