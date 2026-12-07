"""Save selected review pictures after OCR family membership is known."""

import os
from pathlib import Path

from .visual_profiling import measured


def resolve_review_directory(document, path):
    from .video_translation import visual_sidecar
    recorded = document.get("processing", {}).get("review_directory")
    if not recorded:
        return visual_sidecar(path, ".review")
    root = path.parent / Path(recorded).expanduser()
    sibling = path.parent / recorded.replace("\\", "/").rsplit("/", 1)[-1]
    return next((candidate for candidate in (root, sibling, visual_sidecar(path, ".review"))
                 if candidate.is_dir()), root)


def rebase_review_directory(document, source, destination):
    processing = document.get("processing", {})
    if not processing.get("review_directory"):
        return document
    root = resolve_review_directory(document, source)
    try:
        reference = os.path.relpath(root, destination.parent)
    except ValueError:  # Windows paths on different drives.
        reference = str(root.resolve())
    return dict(document, processing=dict(processing, review_directory=reference))


def save_review_image(image, path, *, overwrite):
    from .synthesis import publish, temporary_path

    if not overwrite and path.is_file():
        return
    temporary = temporary_path(path)
    try:
        image.save(temporary, format="PNG" if path.suffix == ".png" else "JPEG")
        try:
            publish(temporary, path, overwrite)
        except FileExistsError:
            if overwrite or not path.is_file():
                raise
    finally:
        temporary.unlink(missing_ok=True)


def frames_showing_element(document, frames, identifier, *, motion_threshold=3.0, max_position_percent=None):
    """Visible occurrences of this exact element, including unobserved samples."""
    from .visual_motion import TextMotion
    from .visual_timeline import active_at
    track = next((track for track in document["tracks"] if track["id"] == identifier), None)
    if track is None or not track.get("enabled", True) or track.get("merge_hidden") or track.get("copy_backup"):
        return set()
    track = TextMotion(document, motion_threshold, max_position_percent=max_position_percent).timeline(track)
    return {frame["name"] for frame in frames if active_at(track, frame["timestamp"])}


def frames_containing_element(document, frames, identifier, *, motion_threshold=3.0, max_position_percent=None):
    """Recorded associations, including excluded, locally hidden and dormant text."""
    from .visual_timeline import display_spans
    track = next((track for track in document["tracks"] if track["id"] == identifier), None)
    if track is None:
        return set()
    references = [track.get("review_image"), track.get("review_frame", {}).get("image"),
                  *(item.get("sample_image") for item in track.get("observations", []))]
    associated = {str(value).replace("\\", "/").rsplit("/", 1)[-1] for value in references if value}
    raw = {key: value for key, value in track.items() if key not in ("merge_hidden", "copy_backup")}
    spans = [*display_spans(raw, include_hidden=True), (track["start"], track["end"])]
    visible = frames_showing_element(document, frames, identifier, motion_threshold=motion_threshold,
                                     max_position_percent=max_position_percent)
    return {frame["name"] for frame in frames if frame["name"] in associated or frame["name"] in visible
            or any(start <= frame["timestamp"] < end for start, end in spans)}


def review_frame_mode(document):
    """Older documents retain disk-first review behavior."""
    return document.get("processing", {}).get("ocr_save_review_frames", "all")


def review_frame_path(session, frame):
    """Look up referenced JPEGs only when the recorded policy is all."""
    if frame.get("rerun_ocr"):
        return None  # Old annotated JPEGs describe the previous detections.
    if frame.get("name") in getattr(session, "original_frames", {}):
        return None
    if review_frame_mode(session.document) != "all" or not frame.get("image"):
        return None
    path = session.review_directory / frame["image"]
    return path if path.is_file() else None


def load_frame_thumbnail(session, frame):
    """Load saved or source-video pictures off Tk's thread."""
    from .visual_transfer_ui import frame_image

    image = frame_image(session, frame)
    image.thumbnail((90, 55))
    return image


def save_parent_review_frames(document, media, directory, *, preserve_existing=False):
    """Decode parents and ungrouped samples without writing child pictures."""
    import av
    from PIL import ImageDraw

    groups = document.get("processing", {}).get("visual_review", {}).get("similar_frame_groups", [])
    children = {name for group in groups for name in group.get("child_frames", [])}
    records = document.get("frame_ocr", {}).get("frames", [])
    selected = {record["pts"]: record for record in records if record["id"] + ".jpg" not in children}
    if not selected:
        return
    directory.mkdir(parents=True, exist_ok=True)
    regions = {}
    for track in document["tracks"]:
        for observation in track.get("observations", []):
            if observation.get("pts") in selected:
                regions.setdefault(observation["pts"], []).append((track, observation))
    paths = {}
    with av.open(str(media)) as container:
        for frame in container.decode(container.streams.video[0]):
            record = selected.get(frame.pts)
            if record is None:
                continue
            image = measured("frame_to_image", frame.to_image)
            draw = ImageDraw.Draw(image)
            for track, observation in regions.get(frame.pts, []):
                box = observation.get("bbox", track["bbox"])
                color = "gray" if track.get("automatic_discard") else "red" if track["review_reasons"] else "lime"
                draw.rectangle(box, outline=color, width=2)
            image.thumbnail((1280, 1280))
            path = directory / (record["id"] + ".jpg")
            measured("save_context", save_review_image, image, path, overwrite=not preserve_existing)
            paths[frame.pts] = path.name
            if len(paths) == len(selected):
                break
    if len(paths) != len(selected):
        raise ValueError("Could not decode all selected parent review frames from the source video.")
    for record in records:
        record["image"] = paths.get(record["pts"])
    for track in document["tracks"]:
        initial = track.get("review_frame", {})
        initial["image"] = paths.get(initial.get("pts"))
        track["review_image"] = initial["image"]
        for observation in track.get("observations", []):
            observation["sample_image"] = paths.get(observation.get("pts"))
