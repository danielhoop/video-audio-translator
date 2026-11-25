"""Fresh translations executed only by the ordered review save worker."""

from datetime import datetime, timezone


class ReviewTranslations:
    def __init__(self, config_path=None, auto_install=False, translation_threads=1):
        self.config_path, self.auto_install = config_path, auto_install
        self.translation_threads = translation_threads
        self.completed = {}
        self.reported = set()
        self.backends = {}

    def apply(self, document, progress=None):
        from .visual_retranslation import translate_again
        tracks, errors = [], []
        total = sum(bool(track.get("_translation_request")) for track in document["tracks"]
                    if not track.get("copy_backup") and not track.get("merge_hidden"))
        completed = 0
        for track in document["tracks"]:
            request = track.get("_translation_request")
            if not request or track.get("copy_backup", False) or track.get("merge_hidden", False):
                tracks.append(track)
                continue
            completed += 1
            report = (lambda message: progress(f"{track['id']} ({completed}/{total}): {message}")) if progress else None
            language = track.get("language", document["source_language"])
            key = (request, track["text"], language, document.get("target_language"))
            if key not in self.completed:
                try:
                    if report:
                        report("Preparing the recorded translation backend…")
                    translated, provenance = translate_again(document, track["text"], language,
                                                              self.config_path, self.auto_install, progress=report,
                                                              backend_cache=self.backends,
                                                              **({"threads": self.translation_threads}
                                                                 if self.translation_threads != 1 else {}))
                    self.completed[key] = (translated, provenance, None, datetime.now(timezone.utc).isoformat())
                except BaseException as error:
                    self.completed[key] = (None, None, str(error), datetime.now(timezone.utc).isoformat())
                if len(self.completed) > 1000:
                    self.completed.pop(next(iter(self.completed)))
            translated, provenance, error, completed_at = self.completed[key]
            result = dict(track)
            result.pop("_translation_request", None)
            result["last_review_translation_request"] = request
            if error is not None:
                result.update(translation_status="needs-translation", review_translation_error=error)
                if track.get("translated_text"):
                    result["translation_outdated"] = True
                if key not in self.reported:
                    errors.append(f"{track['id']}: {error}. Corrected source text was kept; use Translate again to retry.")
                    self.reported.add(key)
            else:
                result.update(translated_text=translated, translation_status="translated")
                if 'translation_model_text' in provenance:
                    result['translation_model_text'] = provenance['translation_model_text']
                else:
                    result.pop('translation_model_text', None)
                result.pop("translation_outdated", None)
                result.pop("review_translation_error", None)
                result.pop("translation_dictionary_review", None)
                result["review_history"] = [*track.get("review_history", []), {
                    "action": "review-translate", "time": completed_at,
                    "request": request, "source_text": track["text"], "translated_text": translated,
                    "previous_translation": track.get("translated_text"), "settings": provenance}]
            tracks.append(result)
        return dict(document, tracks=tracks), errors
