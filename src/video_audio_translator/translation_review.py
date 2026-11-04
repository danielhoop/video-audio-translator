"""Headless editing model for the speech translation review window."""

import copy
import os
import re
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from .language_config import language_config_path, load_language_config, normalized_term, save_translation_reviews
from .translation_assessment import atomic_json, digest, file_fingerprint, index_items, read_json, saved_assessment_items


FILTERS = ("Needs review", "All", "Poor", "Medium", "Good", "Unmatched / errors", "Reviewed", "Unassessed")
TERM_FILTERS = ("All", "Needs review", "Done", "Automatic", "Approved", "Rejected")


def integrate_terms(text, terms):
    """Literal Unicode word-boundary matches, evaluated once against original text."""
    evidence, spans = [], []
    for term in terms:
        replacement = term["target_text"]
        record = {"source": term["source_text"], "replacement": replacement, "term_key": term["key"]}
        pattern = lambda value: re.compile(r"(?<!\w)" + re.escape(value) + r"(?!\w)")
        present = [match.span() for match in pattern(replacement).finditer(text)]
        matches = {}
        for candidate in sorted(set([term["model_text"], *term["wrong_translations"]]), key=len, reverse=True):
            if candidate and candidate != replacement:
                for match in pattern(candidate).finditer(text):
                    matches.setdefault(match.span(), match.group())
        # A short recorded form inside a longer phrase is the same occurrence.
        matches = {span: value for span, value in matches.items() if not any(
            other != span and other[0] <= span[0] and span[1] <= other[1] for other in matches)}
        # The desired short term inside an older longer user wording is not an
        # already-applied correction (e.g. remove quotes around a model term).
        present = [span for span in present if not any(start <= span[0] and span[1] <= end for start, end in matches)]
        matches = {span: value for span, value in matches.items() if not any(start <= span[0] and span[1] <= end for start, end in present)}
        if present:
            evidence.append({**record, "status": "ambiguous" if matches else "already_applied", "matches": len(matches)+len(present)})
            continue
        if len(matches) != 1:
            evidence.append({**record, "status": "not_found" if not matches else "ambiguous", "matches": len(matches)})
            continue
        (start, end), search = next(iter(matches.items()))
        record.update(status="applied", search=search, start=start, end=end)
        evidence.append(record)
        spans.append((start, end, replacement, record))
    conflicting = {index for index, left in enumerate(spans) for other, right in enumerate(spans)
                   if index != other and left[0] < right[1] and right[0] < left[1]}
    for index in conflicting:
        spans[index][3]["status"] = "ambiguous"
    for start, end, replacement, record in sorted(spans, reverse=True, key=lambda value: value[0]):
        if record["status"] == "applied":
            text = text[:start] + replacement + text[end:]
    return text, evidence


class TranslationReviewSession:
    def __init__(self, path, *, language_config=None, run_key=None):
        self.path = Path(path).expanduser().resolve()
        self.fingerprint = file_fingerprint(self.path)
        self.document = read_json(self.path)
        if not isinstance(self.document, dict) or self.document.get("schema_version") != "1.0" or "tracks" in self.document:
            raise ValueError("Choose a schema 1.0 speech transcript JSON. For visual text use review-video-text.")
        self.segments = index_items(self.document.get("segments"))
        assessment = self.document.get("translation_assessment", {})
        self.run_key = run_key or assessment.get("latest_run")
        self.report = assessment.get("runs", {}).get(self.run_key, {})
        if run_key and not self.report:
            raise ValueError("The requested assessment run does not exist.")
        self.source_language = self.report.get("source_language") or self.document.get("source_language")
        self.target_language = self.report.get("target_language") or self.document.get("language")
        if not self.source_language or self.source_language == self.target_language:
            raise ValueError("A translated speech transcript with a distinct source language is required.")
        self.config_path = Path(language_config or self.report.get("language_config") or language_config_path(self.document)).expanduser().resolve()
        self.srt_path = self.path.with_suffix(".srt")
        if self.config_path in (self.path, self.srt_path):
            raise ValueError("Movie language config must differ from the transcript and subtitles.")
        movie_config = load_language_config(self.config_path, missing_ok=True)
        self.srt_fingerprint = file_fingerprint(self.srt_path)
        self.backup_path = self.path.with_name(self.path.name + ".review.bak")
        original = self.document.get("processing", {}).get("translation_review", {}).get("original_texts", {})
        self.original_texts = {str(key): original.get(str(key), item["text"]) for key, item in self.segments.items()}
        if self.backup_path.exists():
            try:
                backup = read_json(self.backup_path)
                if backup.get("source") == self.document.get("source"):
                    for item in backup.get("segments", []):
                        key = str(item["id"])
                        if key in self.original_texts and key not in original:
                            self.original_texts[key] = item["text"]
            except (OSError, ValueError, KeyError, TypeError):
                pass
        self.rows = []
        visible_ids = {item["id"] for item in self.report.get("items", [])}
        recovered = [{**item, "from_cache": True} for item in saved_assessment_items(assessment, self.run_key)
                     if item.get("quality") == "good" and item["id"] not in visible_ids] if self.report.get("omit_good") else []
        covered = set()
        saved_manual = self.document.get("processing", {}).get("translation_review", {}).get("decisions", {})
        for item in [*self.report.get("items", []), *self.report.get("skipped", []), *recovered]:
            row = copy.deepcopy(item)
            identifiers = [identifier for identifier in row.get("target_ids", []) if identifier in self.segments]
            if not identifiers:
                continue
            row["target_ids"] = identifiers
            row.setdefault("id", f"unmatched-{len(self.rows)+1}")
            row.setdefault("source", " ".join(self.segments[key].get("source_text", "") for key in identifiers))
            row.setdefault("target", " ".join(self.segments[key]["text"] for key in identifiers))
            if not row.get("review") and str(identifiers[0]) in saved_manual:
                row["review"] = copy.deepcopy(saved_manual[str(identifiers[0])])
            covered.update(identifiers)
            self.rows.append(row)
        for identifier, segment in self.segments.items():
            if identifier in covered:
                continue
            self.rows.append({"id": f"segment-{identifier}", "target_ids": [identifier],
                              "source": segment.get("source_text", ""), "target": segment["text"], "status": "unassessed",
                              **({"review": copy.deepcopy(saved_manual[str(identifier)])} if str(identifier) in saved_manual else {})})
        self.rows.sort(key=lambda row: min(self.segments[key]["start"] for key in row["target_ids"]))
        for number, row in enumerate(self.rows):
            row["key"] = str(number)
            if len(row["target_ids"]) == 1 and row.get("target"):
                identifier = str(row["target_ids"][0])
                if identifier not in original:
                    self.original_texts[identifier] = row["target"]
            current = self.current_texts(row)
            reviewed = row.get("review", {}).get("current_texts")
            if reviewed:
                row["stale"] = reviewed != current
            else:
                row["stale"] = " ".join(current.values()) != row.get("target", "")
            row["start"] = min(self.segments[key]["start"] for key in row["target_ids"])
        self.pending_words = []
        self.terms = self.build_terms(movie_config)
        self.dirty = False

    def build_terms(self, movie_config):
        terms = {}
        def add(source, target, status="automatic", wrong=(), reference=None):
            source, target = normalized_term(source), normalized_term(target)
            key = digest([self.source_language, self.target_language, source, target])
            entry = terms.setdefault(key, {"key": key, "source_text": source, "target_text": target,
                                           "original_target_text": target, "status": status,
                                           "model_text": target, "original_text": next(iter(wrong), target), "review": {},
                                           "wrong_translations": [], "references": []})
            for value in wrong:
                if value not in entry["wrong_translations"]:
                    entry["wrong_translations"].append(value)
            if reference and reference not in entry["references"]:
                entry["references"].append(reference)
            return entry
        for item in movie_config.get("translation_suggestions", []):
            if (item["source_language"], item["target_language"]) == (self.source_language, self.target_language):
                entry = add(item["source_text"], item["target_text"], item["status"], item.get("wrong_translations", []))
                if item.get("review"):
                    entry["review"] = copy.deepcopy(item["review"])
                    entry["model_text"] = item["review"]["model_text"]
                    entry["original_text"] = item["review"]["original_text"]
        for item in movie_config.get("translation_extension", []):
            if self.source_language in item and self.target_language in item:
                add(item[self.source_language], item[self.target_language])["status"] = "approved"
        for item in self.report.get("terminology", []):
            add(item["source_text"], item["target_text"], wrong=item.get("wrong_translations", []))
        for row in self.rows:
            for index, word in enumerate(row.get("words", [])):
                saved = next((value for value in reversed(row.get("review", {}).get("word_decisions", []))
                              if normalized_term(value["source_text"]) == normalized_term(word["source"])
                              and value.get("original_target_text") == word["translated_correctly"]), None)
                entry = add(word["source"], saved["target_text"] if saved else word["translated_correctly"],
                            saved["status"] if saved else "automatic", [word["translated_wrong"]], (row["key"], index))
                if saved:
                    entry["status"] = saved["status"]
                    if saved.get("review"):
                        entry["review"] = copy.deepcopy(saved["review"])
                if not entry["review"]:
                    entry["model_text"] = word["translated_correctly"]
                    entry["original_text"] = word["translated_wrong"]
                else:
                    entry["model_text"] = entry["review"]["model_text"]
                    entry["original_text"] = entry["review"]["original_text"]
        return sorted(terms.values(), key=lambda item: (item["source_text"].casefold(), item["target_text"].casefold()))

    def filtered_terms(self, selected="All", search=""):
        search = search.casefold()
        return [term for term in self.terms if (selected == "All" or term["status"] == selected.lower()
                or selected == "Done" and term.get("review", {}).get("done")
                or selected == "Needs review" and not term.get("review", {}).get("done"))
                and search in " ".join([term["source_text"], term["target_text"], *term["wrong_translations"]]).casefold()]

    def superseded_term(self, term):
        if term["status"] != "rejected":
            return None
        return next((other for other in self.terms if other is not term and other["status"] == "approved"
                     and normalized_term(other["source_text"]) == normalized_term(term["source_text"])
                     and normalized_term(other["target_text"]) != normalized_term(term["target_text"])), None)

    def decide_term(self, key, target_text, *, approved=True, action=None, user_input=None):
        term = next(term for term in self.terms if term["key"] == key)
        replacement = self.superseded_term(term)
        if replacement:
            raise ValueError(f"This rejected candidate was superseded by the approved translation {replacement['target_text']!r}. "
                             "Select the approved entry to change it; the historical candidate cannot overwrite it.")
        typed = target_text if user_input is None else user_input
        target_text = target_text.strip()
        if not target_text:
            raise ValueError("Enter a nonempty target term.")
        collisions = [other for other in self.terms if other is not term
                      and normalized_term(other["source_text"]) == normalized_term(term["source_text"])
                      and normalized_term(other["target_text"]) == normalized_term(target_text)]
        for other in collisions:
            for reference in other["references"]:
                if reference not in term["references"]:
                    term["references"].append(reference)
            for wrong in other["wrong_translations"]:
                if wrong not in term["wrong_translations"]:
                    term["wrong_translations"].append(wrong)
            self.terms.remove(other)
        stamp = datetime.now(timezone.utc).isoformat()
        event = {"action": action or ("save_current" if approved else "reject_model"), "user_text": target_text,
                 "user_input": typed,
                 "status": "approved" if approved else "rejected", "done": True, "updated_at": stamp}
        review = {**event, "original_text": term["original_text"], "model_text": term["model_text"],
                  "history": [*term.get("review", {}).get("history", []), event]}
        wrong = list(term["wrong_translations"])
        if term["model_text"] != target_text and term["model_text"] not in wrong:
            wrong.append(term["model_text"])
        decision = {"source_language": self.source_language, "target_language": self.target_language,
                    "source_text": term["source_text"], "target_text": target_text,
                    "original_target_text": term["target_text"], "status": "approved" if approved else "rejected",
                    "wrong_translations": wrong, "review": review}
        self.pending_words.append(decision)
        for row_key, index in term["references"]:
            row = self.row(row_key)
            row_decision = {**decision, "original_target_text": row["words"][index]["translated_correctly"]}
            row.setdefault("review", {}).setdefault("word_decisions", []).append(row_decision)
        term.update(target_text=target_text, status=decision["status"], review=review)
        for row_key in {row_key for row_key, index in term["references"]}:
            row = self.row(row_key)
            baseline = row["review"].get("user_corrected_text") or row.get("corrected_text") or row.get("target", "")
            # The previous user wording may differ from the original model term.
            # Include it explicitly so editing the same term twice replaces it once.
            previous_form = decision["original_target_text"]
            rule = {**term, "wrong_translations": [*term["wrong_translations"], previous_form]}
            suggestion, evidence = integrate_terms(baseline, [rule])
            row["review"].setdefault("user_corrected_history", []).append({"before": baseline, "after": suggestion,
                "term_key": term["key"], "updated_at": stamp, "evidence": copy.deepcopy(evidence)})
            if any(value["status"] in ("applied", "already_applied") for value in evidence):
                row["review"]["user_corrected_text"] = suggestion
            current_evidence = {value["term_key"]: value for value in [*row["review"].get("term_integration", []), *evidence]}
            row["review"]["term_integration"] = list(current_evidence.values())
            row["review"]["term_review_needed"] = bool(evidence) and (
                any(item["status"] in ("not_found", "ambiguous") for item in current_evidence.values())
                or suggestion != " ".join(self.current_texts(row).values()))
        self.dirty = True

    def model_sentence(self, row):
        review = row.get("review", {})
        return review.get("user_corrected_text") or row.get("corrected_text"), review.get("term_integration", [])

    def term_context(self, key):
        term = next(term for term in self.terms if term["key"] == key)
        return [{"phrase_id": self.row(row_key)["id"], "source": self.row(row_key).get("source", ""),
                 "recorded": self.row(row_key).get("target", ""), "model": self.row(row_key).get("corrected_text") or "",
                 "user_corrected": self.row(row_key).get("review", {}).get("user_corrected_text", "")}
                for row_key in dict.fromkeys(row_key for row_key, index in term["references"])]

    def current_texts(self, row):
        return {str(identifier): self.segments[identifier]["text"] for identifier in row["target_ids"]}

    def filtered(self, selected="Needs review", search=""):
        def matches(row):
            review = row.get("review", {}).get("status")
            reviewed = review in ("accepted", "edited", "dismissed") and not row.get("stale")
            quality = row.get("quality", "")
            error = row.get("status") not in ("assessed", "unassessed")
            needed = row.get("stale") or row.get("review", {}).get("term_review_needed") or not reviewed and (quality in ("poor", "medium") or error or row.get("status") == "unassessed")
            allowed = {"Needs review": needed, "All": True, "Poor": quality == "poor", "Medium": quality == "medium",
                       "Good": quality == "good", "Unmatched / errors": error, "Reviewed": reviewed,
                       "Unassessed": row.get("status") == "unassessed"}
            haystack = " ".join(str(row.get(key, "")) for key in ("source", "target", "reason", "corrected_text", "words"))
            return allowed.get(selected, True) and search.casefold() in haystack.casefold()
        return [row for row in self.rows if matches(row)]

    def row(self, key):
        return next(row for row in self.rows if row["key"] == str(key))

    def accept_phrase_terms(self, key):
        row = self.row(key)
        for word in row.get("words", []):
            if not isinstance(word.get("translated_correctly"), str) or not word["translated_correctly"].strip():
                raise ValueError("Every model term must have a nonempty suggested translation before accepting the phrase.")
        for index, word in enumerate(row.get("words", [])):
            reference = (row["key"], index)
            term = next(term for term in self.terms if reference in term["references"])
            preferred = self.superseded_term(term)
            if preferred:
                # This is an explicit acceptance of the whole model phrase,
                # applied through the current preferred entry, not history.
                term["references"].remove(reference)
                if reference not in preferred["references"]:
                    preferred["references"].append(reference)
                term = preferred
            self.decide_term(term["key"], word["translated_correctly"], action="accept_model",
                             user_input=term["target_text"])

    def decide(self, key, texts=None, *, dismiss=False, action=None, user_input_texts=None):
        row = self.row(key)
        typed = copy.deepcopy(user_input_texts if user_input_texts is not None else texts if texts is not None else self.current_texts(row))
        if texts is not None and set(texts) != set(self.current_texts(row)):
            raise ValueError("Supply text for every segment in this phrase; timings and IDs cannot be reassigned.")
        changed = False
        for identifier in row["target_ids"]:
            if texts is None:
                continue
            value = texts[str(identifier)].strip()
            if not value:
                raise ValueError("A translated segment cannot be empty.")
        if action == "accept_model":
            self.accept_phrase_terms(key)
        for identifier in row["target_ids"]:
            if texts is None:
                continue
            segment = self.segments[identifier]
            value = texts[str(identifier)].strip()
            if value != segment["text"]:
                changed = True
                segment["text"] = value
                for field in ("words", "subtitle_cues", "synthesis_text", "speech_preparation"):
                    segment.pop(field, None)
        previous = row.get("review", {})
        stamp = datetime.now(timezone.utc).isoformat()
        event = {"action": action or ("reject_model" if dismiss else "save_current"), "current_texts": self.current_texts(row),
                 "user_input_texts": typed,
                 "updated_at": stamp, "done": True}
        row["review"] = {**previous, **event, "status": "dismissed" if dismiss else "edited" if changed else "accepted",
                         "user_texts": self.current_texts(row), "original_texts": {str(key): self.original_texts[str(key)] for key in row["target_ids"]},
                         "model_text": row.get("corrected_text"), "term_review_needed": False,
                         "history": [*previous.get("history", []), event], "word_decisions": previous.get("word_decisions", [])}
        if changed and not dismiss and event["action"] != "accept_model":
            row["review"]["user_corrected_text"] = " ".join(self.current_texts(row).values())
        row["stale"] = False
        self.document["text"] = " ".join(segment["text"] for segment in self.document["segments"])
        self.dirty = True

    def decide_word(self, key, index, target_text, *, approved=True):
        term = next(term for term in self.terms if (str(key), index) in term["references"])
        self.decide_term(term["key"], target_text, approved=approved)

    def snapshot(self):
        result = copy.deepcopy(self.document)
        report = result.get("translation_assessment", {}).get("runs", {}).get(self.run_key, {})
        by_id = {row["id"]: row for row in self.rows}
        for item in report.get("items", []):
            if item["id"] in by_id and by_id[item["id"]].get("review"):
                item["review"] = copy.deepcopy(by_id[item["id"]]["review"])
        manual = result.setdefault("processing", {}).setdefault("translation_review", {})
        manual.update(updated_at=datetime.now(timezone.utc).isoformat(), language_config=str(self.config_path))
        manual["original_texts"] = copy.deepcopy(self.original_texts)
        manual["terms"] = [{key: copy.deepcopy(term[key]) for key in
                             ("source_text", "target_text", "original_text", "model_text", "status", "review")}
                            for term in self.terms if term.get("review")]
        manual["decisions"] = {str(identifier): copy.deepcopy(row["review"]) for row in self.rows if row.get("review")
                               for identifier in row["target_ids"]}
        # A shared explicit config choice is used by later visual/speech steps.
        result["processing"]["language_config"] = str(self.config_path)
        return result, copy.deepcopy(self.pending_words)

    def save(self, snapshot, *, update_srt=True):
        document, words = snapshot
        if file_fingerprint(self.path) != self.fingerprint:
            raise ValueError("Transcript changed externally. Your staged edits were retained; reopen or save a copy.")
        if update_srt and file_fingerprint(self.srt_path) != self.srt_fingerprint:
            raise ValueError("Subtitles changed externally. Save with subtitle updating disabled to preserve those edits.")
        temporary = None
        try:
            if update_srt:
                from .output import render_srt, subtitle_layout
                document.setdefault("output", {})["subtitle_layout"] = subtitle_layout(document["segments"])
                with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=self.path.parent,
                                                 suffix=".srt.tmp", delete=False) as handle:
                    temporary = Path(handle.name)
                    handle.write(render_srt(document["segments"]))
            if words:
                save_translation_reviews(self.config_path, words)
            # Back up only once; never overwrite the original review backup.
            if not self.backup_path.exists():
                with self.backup_path.open("xb") as backup:
                    backup.write(self.path.read_bytes())
            atomic_json(self.path, document, expected=self.fingerprint, check_expected=True)
            self.fingerprint = file_fingerprint(self.path)
            if update_srt:
                if file_fingerprint(self.srt_path) != self.srt_fingerprint:
                    raise ValueError("JSON saved; subtitles changed externally and were preserved. Retry after resolving the subtitle conflict.")
                if self.srt_path.exists():
                    backup = self.srt_path.with_name(self.srt_path.name + ".review.bak")
                    if not backup.exists():
                        with backup.open("xb") as handle:
                            handle.write(self.srt_path.read_bytes())
                os.replace(temporary, self.srt_path)
                self.srt_fingerprint = file_fingerprint(self.srt_path)
            self.document = document
            self.segments = index_items(self.document["segments"])
            self.pending_words.clear()
            self.dirty = False
        finally:
            if temporary:
                temporary.unlink(missing_ok=True)


def run_translation_review(args):
    from .translation_review_ui import open_review
    return open_review(args)
