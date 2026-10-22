"""Decode a selected audio stream without requiring an FFmpeg executable."""

from pathlib import Path


def media_duration(path: Path, *, video=False, audio_stream=0):
    import av
    from .visual_progress import video_duration

    with av.open(str(path)) as container:
        streams = container.streams.video if video else container.streams.audio
        index = 0 if video else audio_stream
        if not 0 <= index < len(streams):
            raise ValueError("The selected media stream is unavailable.")
        duration = video_duration(streams[index], container)
    if duration is None:
        raise ValueError("Cannot determine input duration for range filenames.")
    return duration


def inspect_media(path: Path) -> dict:
    """Report zero-based audio indices separately from container stream indices."""
    import av

    if not path.is_file():
        raise ValueError(f"Input file not found: {path}")
    with av.open(str(path)) as container:
        tracks = []
        for index, stream in enumerate(container.streams.audio):
            tracks.append({"audio_stream": index, "container_stream": stream.index,
                           "codec": stream.codec_context.name,
                           "language": stream.metadata.get("language", "unknown"),
                           "title": stream.metadata.get("title", ""),
                           "channels": len(stream.codec_context.layout.channels),
                           "bit_rate_bps": stream.codec_context.bit_rate})
        from .visual_progress import video_duration

        return {"has_video": bool(container.streams.video), "audio_tracks": tracks,
                "video_duration_seconds": video_duration(container.streams.video[0], container)
                if container.streams.video else None}


def list_audio_tracks(path: Path) -> None:
    tracks = inspect_media(path)["audio_tracks"]
    if not tracks:
        print("No audio tracks found.")
    for track in tracks:
        rate = track["bit_rate_bps"]
        bitrate = f"{rate / 1000:g} kb/s" if rate else "unknown bitrate"
        print(f"--audio-stream {track['audio_stream']}: {track['language']}, "
              f"{track['codec']}, {track['channels']} channel(s), {bitrate}"
              + (f", {track['title']}" if track["title"] else ""))


def decode_audio(path: Path, audio_stream: int, *, metadata: dict | None = None):
    import av
    import numpy as np

    chunks = []
    with av.open(str(path)) as container:
        count = len(container.streams.audio)
        if not 0 <= audio_stream < count:
            raise ValueError(
                f"Input has {count} audio stream(s); --audio-stream {audio_stream} is unavailable. "
                "Audio stream numbering starts at 0."
            )
        stream = container.streams.audio[audio_stream]
        if metadata is not None:
            bit_rate = stream.codec_context.bit_rate
            metadata.update({
                "audio_bit_rate_bps": bit_rate if type(bit_rate) is int and bit_rate > 0 else None,
                "audio_codec": stream.codec_context.name,
                "original_sample_rate_hz": stream.codec_context.sample_rate,
            })
        resampler = av.AudioResampler(format="s16", layout="mono", rate=16000)
        for frame in container.decode(audio=audio_stream):
            # Preserve elapsed samples, rather than packet timestamps, during resampling.
            frame.pts = None
            for resampled in resampler.resample(frame):
                chunks.append(resampled.to_ndarray().reshape(-1))
        for resampled in resampler.resample(None):
            chunks.append(resampled.to_ndarray().reshape(-1))
    if not chunks:
        raise ValueError("The selected audio stream contains no decodable samples.")
    return np.concatenate(chunks).astype(np.float32) / 32768.0
