"""Language-aware visual translation pivots and explicit reverse synchronization."""

from .interaction import read_input

import copy
import math
import sys

from .models import normalize_language


def language_fields(document):
    fields = {normalize_language(document["source_language"]): "text"}
    secondary = document.get("secondary_source_language")
    historical_secondary = (document.get("processing", {}).get("visual_pivot")
                            and secondary == document.get("ocr_source_language")
                            and not any(track.get("enabled") and track.get("language") == secondary
                                        for track in document["tracks"]))
    if secondary and not historical_secondary:
        fields[normalize_language(secondary)] = "text"
    if document.get("stage") == "translated":
        target = normalize_language(document["target_language"])
        if target in fields:
            raise ValueError("Visual language occurs in both source and target fields; selection is ambiguous.")
        fields[target] = "translated_text"
    return fields


def select_translation_source(document, language):
    """Promote the selected target language without changing raw OCR evidence."""
    language = normalize_language(language)
    # Mixed OCR may already contain the saved target as its secondary source.
    # An explicit pivot selects native source text for those regions and the
    # saved translation for all other regions; no global field choice is needed.
    mixed_target = (document.get("stage") == "translated"
                    and normalize_language(document["target_language"]) == language
                    and document.get("secondary_source_language")
                    and normalize_language(document["secondary_source_language"]) == language
                    and normalize_language(document["source_language"]) != language)
    field = "translated_text" if mixed_target else language_fields(document).get(language)
    if field is None:
        raise ValueError("Visual JSON does not contain --source-language in its language metadata.")
    if field == "text":
        if normalize_language(document["source_language"]) != language:
            raise ValueError("--source-language must select the primary source or the saved target language.")
        return document
    result = copy.deepcopy(document)
    original = document["source_language"]
    result["source_language"] = language
    result.pop("secondary_source_language", None)
    retained_languages = set()
    missing, unreviewed = [], []
    for track in result["tracks"]:
        native = normalize_language(track.get("language", original)) == language
        value = track.get("text" if native else field)
        if not value:
            # Preserve inclusion and original-language evidence, but do not send
            # this text to a model for the selected pivot language.
            track["pivot_source_missing"] = True
            track.pop(field, None)
            if track["enabled"] and not track.get("merge_hidden"):
                missing.append(track["id"])
            retained_languages.add(track.get("language", original))
            continue
        if not native and track["enabled"] and (track.get("_translation_request") or track.get("translation_outdated")):
            unreviewed.append(track["id"])
        track["text"], track["language"] = value, language
        track.pop("pivot_source_missing", None)
        for key in ("dictionary_review", "translation_dictionary_review", "translation_status",
                    "translation_outdated", "_translation_request", "review_translation_error", "last_review_translation_request"):
            track.pop(key, None)
    if len(retained_languages) > 1:
        raise ValueError("Rejected regions contain multiple untranslated languages; complete their translations before pivoting.")
    if retained_languages:
        result["secondary_source_language"] = retained_languages.pop()
    result["ocr_source_language"] = document.get("ocr_source_language", original)
    result.setdefault("processing", {})["visual_pivot"] = {
        "source_language": original, "pivot_language": language, "source_field": field,
        "missing_translation_tracks": missing, "unreviewed_translation_tracks": unreviewed}
    if missing or unreviewed:
        from .stage_warnings import warn
        warn('VISUAL_PIVOT_REVIEW', f"Visual pivot continuing with review candidates: {len(unreviewed)} included regions "
              f"use saved {language} translations marked outdated/pending; {len(missing)} included regions "
              f"have no {language} translation and will retain original video text (no target overlay).",
             unreviewed_tracks=unreviewed, missing_translation_tracks=missing)
    # Historical translation model settings must never service new review edits.
    result["processing"].pop("translation", None)
    return result


def mirror_documents(source, destination, *, mirror_attributes=False, mirror_added_deleted_regions=False):
    from .video_translation import validate_visual
    from .visual_frame_text import update_frame_text_lengths

    validate_visual(source)
    validate_visual(destination)
    if mirror_added_deleted_regions and not mirror_attributes:
        raise ValueError("--mirror-added-deleted-regions requires --mirror-attributes.")
    # Keep media identity strict, allowing only sub-microsecond serialization
    # differences in timeline metadata.
    timing_fields = {"time_origin", "duration", "preview_seconds", "media_duration_seconds"}
    source_media, destination_media = source["source"], destination["source"]
    same_media = source_media.keys() == destination_media.keys() and all(
        (math.isclose(left, destination_media[key], rel_tol=0, abs_tol=1e-6)
         if key in timing_fields and isinstance(left, (int, float))
         and isinstance(destination_media[key], (int, float))
         else left == destination_media[key])
        for key, left in source_media.items())
    if not same_media:
        raise ValueError("Mirror-back requires visual JSONs for the same media and time range.")
    # A translated mixed-language OCR document can retain native target-language
    # regions. Mirroring to its original OCR document selects the source fields.
    original_source = (destination.get("stage") == "ocr"
                       and source["source_language"] == destination["source_language"]
                       and source.get("secondary_source_language") == destination.get("secondary_source_language"))
    if original_source:
        source_fields = destination_fields = {normalize_language(source["source_language"]): "text"}
    else:
        source_fields, destination_fields = language_fields(source), language_fields(destination)
    shared = source_fields.keys() & destination_fields.keys()
    if len(shared) != 1:
        raise ValueError("Mirror-back requires exactly one overlapping language.")
    language = shared.pop()
    src_field, dst_field = source_fields[language], destination_fields[language]
    result = copy.deepcopy(destination)
    previous = {track["id"]: track for track in destination["tracks"]}
    incoming_ids = {track["id"] for track in source["tracks"]}
    if incoming_ids != previous.keys() and not mirror_added_deleted_regions:
        added, deleted = incoming_ids - previous.keys(), previous.keys() - incoming_ids
        raise ValueError(f"Mirror-back region IDs differ ({len(added)} added, {len(deleted)} deleted). "
                         "Check that both files originate from the same OCR run. "
                         "Use --mirror-attributes --mirror-added-deleted-regions to sync these changes explicitly.")
    # OCR evidence and each document's other language remain destination-owned.
    protected = {"text", "translated_text", "language", "raw_text", "confidence", "observations",
                 "dictionary_review", "translation_dictionary_review", "review_history",
                 "translation_status", "translation_outdated", "_translation_request",
                 "last_review_translation_request", "review_translation_error"}
    tracks = []
    for incoming in source["tracks"]:
        old = previous.get(incoming["id"])
        native_source = (original_source and incoming.get("language", language)
                         in {language, destination.get("secondary_source_language")})
        if old is None:
            same_source_language = (src_field == dst_field == "text"
                                    and source["source_language"] == destination["source_language"]
                                    and (incoming.get("language", source["source_language"]) == language or native_source)
                                    and bool(incoming.get("text", "").strip()))
            if not same_source_language and (src_field != "text" or dst_field != "translated_text"
                    or source.get("ocr_source_language") != destination["source_language"]
                    or not incoming.get("raw_text", "").strip()):
                raise ValueError(f"New track {incoming['id']} lacks original-language OCR evidence for mirror-back.")
            old = copy.deepcopy(incoming)
            old["text"] = incoming["text"] if same_source_language else incoming["raw_text"]
            old["language"] = incoming.get("language", language) if same_source_language else destination["source_language"]
            for key in ("translated_text", "dictionary_review", "translation_dictionary_review"):
                old.pop(key, None)
        text = incoming.get(src_field)
        if (not text or (src_field == "text" and incoming.get("language", source["source_language"]) != language
                         and not native_source)):
            if incoming["enabled"]:
                raise ValueError(f"Track {incoming['id']} has no {language} text to mirror.")
            text = old.get(dst_field)
        if src_field == "translated_text" and (incoming.get("translation_outdated") or incoming.get("_translation_request")):
            raise ValueError(f"Track {incoming['id']} has a stale or pending translation.")
        if mirror_attributes:
            track = {key: copy.deepcopy(value) for key, value in incoming.items() if key not in protected}
            track.update({key: copy.deepcopy(value) for key, value in old.items() if key in protected})
        else:
            track = copy.deepcopy(old)
        if text:
            changed = track.get(dst_field) != text
            track[dst_field] = text
            if native_source:
                track["language"] = incoming.get("language", language)
            track.pop("translation_dictionary_review" if dst_field == "translated_text" else "dictionary_review", None)
            if dst_field == "translated_text":
                for key in ("translation_outdated", "_translation_request", "review_translation_error"):
                    track.pop(key, None)
                track["translation_status"] = "reviewed"
            elif changed and track.get("translated_text"):
                track["translation_outdated"] = True
                track["translation_status"] = "needs-translation"
        tracks.append(track)
    if mirror_added_deleted_regions:
        result["tracks"] = tracks
    else:
        updated = {track["id"]: track for track in tracks}
        result["tracks"] = [updated.get(track["id"], track) for track in result["tracks"]]
    processing = result.setdefault("processing", {})
    if mirror_attributes:
        review = source.get("processing", {}).get("visual_review")
        if review is None:
            processing.pop("visual_review", None)
        else:
            processing["visual_review"] = copy.deepcopy(review)
    processing["visual_mirror_back"] = {"language": language, "source_field": src_field,
                                       "destination_field": dst_field, "mirror_attributes": mirror_attributes,
                                       "mirror_added_deleted_regions": mirror_added_deleted_regions}
    result = update_frame_text_lengths(result)
    return validate_visual(result)


def confirm_region_replacement(source, destination):
    """Warn when full mirroring may discard newer manual/merge work."""
    from .dependencies import interactive
    from .output import OperationCancelled

    def count(document):
        # Include hidden/excluded regions, counting a manual merged region once.
        return sum(bool(track.get("merged_from") or track.get("manual_created"))
                   for track in document["tracks"])

    incoming, existing = count(source), count(destination)
    if existing <= incoming:
        return
    message = (f"The input/source file contains {incoming} merged or manually created text regions.\n"
               f"The output/destination file contains {existing} merged or manually created text regions.\n"
               "This suggests that the OUTPUT FILE CONTAINS MORE RECENT CHANGES.\n"
               "Mirroring may remove those changes.")
    if not interactive():
        raise ValueError(message + "\nConfirmation requires an interactive terminal. "
                         "Check the input/output direction and rerun interactively.")
    print(message, file=sys.stderr, flush=True)
    print("Are you absolutely sure you want to proceed? [y,N] ",
          end="", file=sys.stderr, flush=True)
    try:
        answer = read_input().strip().lower()
    except EOFError:
        answer = ""
    if answer not in ("y", "yes"):
        raise OperationCancelled("Cancelled. The destination file was kept unchanged.")


def run_mirror_back(args):
    from .video_translation import is_visual_json_path, load_json, save_json
    from .output import check_outputs

    if args.output is None:
        raise ValueError("--mirror-back requires --output pointing to an existing visual JSON.")
    from .output import output_in_directory
    source = args.input.expanduser().resolve()
    output = output_in_directory(args.output, source)
    if source == output:
        raise ValueError("Mirror-back input and output must differ.")
    if not source.is_file() or not output.is_file() or not is_visual_json_path(output):
        raise ValueError("Mirror-back requires existing input and output visual JSON files.")
    fingerprint = output.read_bytes()
    source_document, destination_document = load_json(source), load_json(output)
    result = mirror_documents(source_document, destination_document,
                              mirror_attributes=getattr(args, "mirror_attributes", False),
                              mirror_added_deleted_regions=getattr(args, "mirror_added_deleted_regions", False))
    # Selecting mirror-back explicitly authorizes updating its existing destination.
    # Retain an explicit --overwrite false as a refusal to replace it.
    overwrite = check_outputs((output,), source, None,
                              True if args.overwrite is None else args.overwrite)
    if getattr(args, "mirror_added_deleted_regions", False):
        confirm_region_replacement(source_document, destination_document)
    if output.read_bytes() != fingerprint:
        raise ValueError("Mirror-back destination changed while preparing the update; retry after saving/closing review.")
    from .stage_warnings import attach_warnings
    save_json(output, attach_warnings(result), overwrite)
    args.result_translation_json = output
    print(f"Mirrored visual text: {output}")
    return 0
