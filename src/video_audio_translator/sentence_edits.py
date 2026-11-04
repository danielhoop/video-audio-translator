"""Confirmed sentence corrections across sibling transcripts and subtitle pairs."""

import copy
import json
import os
import re
import tempfile
import textwrap
import uuid
from datetime import datetime, timezone
from pathlib import Path


def sentence_text(value):
    return " ".join((value or "").split())


def rebase_span(context, word, old_text, new_text):
    pattern = re.compile(r"(?<!\w)" + re.escape(word) + r"(?!\w)")
    old = list(pattern.finditer(old_text))
    ordinal = next((index for index, match in enumerate(old) if match.start() == context.get("character_start")), 0)
    new = list(pattern.finditer(new_text))
    context.pop("character_start", None)
    context.pop("character_end", None)
    if new:
        match = new[min(ordinal, len(new) - 1)]
        context.update(character_start=match.start(), character_end=match.end())


def apply_local_edit(candidates, field, old, new):
    """Update every review context referencing the same sentence, retaining provenance."""
    for candidate in candidates:
        contexts = candidate.get("contexts", [])
        for context in contexts:
            if sentence_text(context.get(field)) != sentence_text(old):
                continue
            edits = context.setdefault("local_sentence_edits", {})
            original = edits.get(field, {}).get("original", context.get(field))
            if field == "target_sentence":
                rebase_span(context, candidate["word"], context.get(field) or "", new)
            context[field] = new
            if sentence_text(original) == sentence_text(new):
                edits.pop(field, None)
            else:
                edits[field] = {"original": original, "text": new}
            if not edits:
                context.pop("local_sentence_edits", None)
            candidate["accepted"] = False
        if contexts:
            candidate.update(source_sentence=contexts[0].get("source_sentence"), target_sentence=contexts[0].get("target_sentence"))


def merge_local_context(fresh, previous, word):
    result = copy.deepcopy(fresh)
    for field, edit in previous.get("local_sentence_edits", {}).items():
        if sentence_text(fresh.get(field)) == sentence_text(edit["text"]):
            continue  # The transcript already contains this local correction.
        if field == "target_sentence":
            rebase_span(result, word, fresh.get(field) or "", edit["text"])
        result[field] = edit["text"]
        result.setdefault("local_sentence_edits", {})[field] = copy.deepcopy(edit)
    return result


def _replace_segments(segments, language, edits, default_language):
    """Replace whole phrases, including source sentences split across segment boundaries."""
    changed = set()
    groups, group = [], []
    for index, segment in enumerate(segments):
        if segment.get("language", default_language) == language:
            group.append(index)
        elif group:
            groups.append(group)
            group = []
    if group:
        groups.append(group)
    for indices in groups:
        for edit in edits:
            if edit["language"] != language or edit['old'] == edit['new']:
                continue
            texts = [sentence_text(segments[index]["text"]) for index in indices]
            joined = " ".join(texts)
            spans, offset = [], 0
            for index, text in zip(indices, texts):
                spans.append((index, offset, offset + len(text)))
                offset += len(text) + 1
            pattern = re.compile(r"(?<!\w)" + re.escape(edit["old"]) + r"(?!\w)")
            for match in reversed(list(pattern.finditer(joined))):
                owners = [(index, start, end) for index, start, end in spans if start < match.end() and end > match.start()]
                if not owners:
                    continue
                replacement = edit["new"].split()
                weights = [max(1, len(joined[max(start, match.start()):min(end, match.end())].split())) for _, start, end in owners]
                used, total, cumulative = 0, sum(weights), 0
                for position, ((index, start, end), weight) in enumerate(zip(owners, weights)):
                    cumulative += weight
                    stop = len(replacement) if position == len(owners) - 1 else round(len(replacement) * cumulative / total)
                    current = sentence_text(segments[index]["text"])
                    prefix = current[:max(0, match.start() - start)] if position == 0 else ""
                    suffix = current[match.end() - start:] if position == len(owners) - 1 else ""
                    text = prefix + " ".join(replacement[used:stop]) + suffix
                    segment = segments[index]
                    segment["text"] = text.strip()
                    if len(owners) == 1 and not prefix and not suffix:
                        segment.pop('translation_model_text', None)
                        if edit.get('translation_model_text') and edit['translation_model_text'] != segment['text']:
                            segment['translation_model_text'] = edit['translation_model_text']
                    if segment.get("translation_model_text") == segment["text"]:
                        segment.pop("translation_model_text", None)
                    segment["words"] = []
                    for key in ("subtitle_cues", "synthesis_text", "metrics"):
                        segment.pop(key, None)
                    segment.pop("translation_outdated", None)
                    changed.add(index)
                    used = stop
    return changed


def _apply_document(document, edits):
    changed = set()
    source_changed = False
    language = document.get("language")
    segments = document.get("segments", [])
    # Source text edits retain translations but explicitly mark them for retranslation.
    for segment in segments:
        for edit in edits:
            if (edit['old'] == edit['new'] and 'translation_model_text' in edit
                    and segment.get('language', language) == edit['language']
                    and sentence_text(segment.get('text')) == edit['old']):
                segment['translation_model_text'] = edit['translation_model_text']
                source_changed = True
        source_language = segment.get("source_language", document.get("source_language"))
        for edit in edits:
            if edit["language"] == source_language and isinstance(segment.get("source_text"), str):
                old = sentence_text(segment["source_text"])
                new = re.sub(r"(?<!\w)" + re.escape(edit["old"]) + r"(?!\w)", lambda _: edit["new"], old)
                if new != old:
                    segment["source_text"] = new
                    segment["translation_outdated"] = True
                    source_changed = True
    for effective in {language, *(segment.get("language", language) for segment in segments)}:
        changed.update(_replace_segments(segments, effective, edits, language))
    if changed:
        document["text"] = " ".join(segment["text"] for segment in segments if segment["text"])
        if "speech_preparation" in document:
            document.setdefault("processing", {})["speech_preparation_outdated"] = True
    original = document.get("original_transcription")
    nested_changed = False
    if isinstance(original, dict) and isinstance(original.get("segments"), list):
        child, nested_changed = _apply_document(original, edits)
        nested_changed = nested_changed or bool(child)
    return changed, source_changed or nested_changed


def _subtitle_text(path, before, after, changed):
    from .output import render_srt, subtitle_layout
    from .srt_sync import read_srt, normalized_srt

    if not path.exists():
        return render_srt([segment for segment in after["segments"] if segment["text"].strip()])
    existing = read_srt(path, preserve_formatting=True)
    layout = subtitle_layout(before["segments"])
    owners = set(changed)
    while True:
        ranges = [(cue["start"], cue["end"]) for cue in layout if owners.intersection(cue["owners"])]
        removed = [cue for cue in existing if any(cue["start"] < end - 0.0005 and cue["end"] > start + 0.0005 for start, end in ranges)]
        expanded = owners | {owner for cue in layout if owners.intersection(cue["owners"]) for owner in cue["owners"]}
        expanded.update(index for index, segment in enumerate(before["segments"]) if any(
            segment["start"] < cue["end"] - 0.0005 and segment["end"] > cue["start"] + 0.0005 for cue in removed))
        if expanded == owners:
            break
        owners = expanded
    kept = [cue for cue in existing if cue not in removed]
    for cue in subtitle_layout([after["segments"][index] for index in sorted(owners) if after["segments"][index]["text"].strip()]):
        text = cue["text"].replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        kept.append({"start": cue["start"], "end": cue["end"], "text": "\n".join(textwrap.wrap(text, 42, break_long_words=False, break_on_hyphens=False))})
    return normalized_srt(sorted(kept, key=lambda cue: (cue["start"], cue["end"])))


class SentenceEditPlan:
    def __init__(self, folder):
        self.folder, self.files, self.documents, self.published = folder, {}, {}, []

    def add(self, path, content):
        before = path.read_bytes() if path.exists() else None
        self.files[path] = (before, content)

    @staticmethod
    def _replace(path, data):
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix='.' + path.name + '.', suffix='.tmp', delete=False) as handle:
            temporary = Path(handle.name)
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        try:
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)

    def publish(self):
        for path, (before, _) in self.files.items():
            if (path.read_bytes() if path.exists() else None) != before:
                raise ValueError(f"File changed outside the review window: {path}. Reload and retry; external edits were preserved.")
        backup = self.folder / '.speech-review-backups'
        backup.mkdir(exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S') + '-' + uuid.uuid4().hex[:8]
        try:
            for path, (before, after) in self.files.items():
                if (path.read_bytes() if path.exists() else None) != before:
                    raise ValueError(f"File changed during propagation: {path}")
                if before is not None:
                    (backup / (path.name + '.' + stamp + '.bak')).write_bytes(before)
                self._replace(path, after)
                self.published.append(path)
        except BaseException:
            self.rollback()
            raise

    def rollback(self):
        for path in reversed(self.published):
            before, after = self.files[path]
            if path.exists() and path.read_bytes() == after:
                if before is None:
                    path.unlink()
                else:
                    self._replace(path, before)
        self.published.clear()


def plan_sentence_edits(input_path, edits):
    input_path = Path(input_path).expanduser().resolve()
    edits = [{"language": edit["language"], "old": sentence_text(edit["old"]), "new": sentence_text(edit["new"]),
              **{key: copy.deepcopy(edit[key]) for key in ('translation_model_text', 'translation_cleanup') if key in edit}}
             for edit in edits]
    if any(not edit["old"] or not edit["new"] for edit in edits):
        raise ValueError("Source and translated sentences must not be empty.")
    edits = [edit for edit in edits if edit["old"] != edit["new"] or 'translation_model_text' in edit]
    reference = json.loads(input_path.read_text(encoding='utf-8-sig'))
    source_path = (reference.get('source') or {}).get('path')
    plan = SentenceEditPlan(input_path.parent)
    matched = [False] * len(edits)
    for path in sorted(input_path.parent.glob('*.json')):
        if '.visual.' in path.name or path.name.endswith('.language-config.json'):
            continue
        try:
            before_bytes = path.read_bytes()
            before = json.loads(before_bytes.decode('utf-8-sig'))
        except (ValueError, UnicodeError):
            continue
        if (not isinstance(before, dict) or before.get('schema_version') != '1.0'
                or not isinstance(before.get('segments'), list) or not isinstance(before.get('language'), str)
                or before.get('task') == 'synthesize' or before.get('kind') == 'visual-text'):
            continue
        media = (before.get('source') or {}).get('path')
        if source_path and media and Path(source_path).resolve() != Path(media).resolve():
            continue
        after = copy.deepcopy(before)
        changed, nested = set(), False
        for index, edit in enumerate(edits):
            affected, embedded = _apply_document(after, [edit])
            changed.update(affected)
            nested = nested or embedded
            matched[index] = matched[index] or bool(affected) or embedded
        if not changed and not nested:
            continue
        after.setdefault('processing', {}).setdefault('sentence_corrections', []).append({
            'applied_at': datetime.now(timezone.utc).isoformat(), 'edits': edits})
        content = (json.dumps(after, ensure_ascii=False, separators=(',', ':'), allow_nan=False) + '\n').encode('utf-8')
        plan.files[path] = (before_bytes, content)
        plan.documents[path] = after
        if changed:
            srt = path.with_suffix('.srt')
            srt_before = srt.read_bytes() if srt.exists() else None
            rendered = _subtitle_text(srt, before, after, changed).encode('utf-8')
            if (srt.read_bytes() if srt.exists() else None) != srt_before:
                raise ValueError(f"Subtitle changed during propagation planning: {srt}")
            plan.files[srt] = (srt_before, rendered)
    if not all(matched):
        raise ValueError("An original sentence no longer matches a transcript in this folder. Reload the file before propagating edits.")
    return plan
