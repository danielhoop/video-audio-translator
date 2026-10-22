"""Accurate, zero-based media cuts through the bundled PyAV codecs."""

from fractions import Fraction


def cut_media(source, destination, start, end, *, origin=0, audio_only=False):
    import av

    lower = Fraction(str(origin)) + Fraction(str(start))
    upper = Fraction(str(origin)) + Fraction(str(end))
    count = 0
    with av.open(str(source)) as original, av.open(str(destination), "w", format="mp4") as output:
        output.metadata.update(original.metadata)
        streams, mapping, resamplers = [], {}, {}
        for stream in original.streams:
            if stream.type == "video" and not audio_only:
                target = output.add_stream("libx264", rate=stream.average_rate or Fraction(25))
                target.width, target.height, target.pix_fmt = stream.width, stream.height, "yuv420p"
                target.time_base = stream.time_base
                target.codec_context.time_base = stream.time_base
                target.codec_context.sample_aspect_ratio = stream.codec_context.sample_aspect_ratio or Fraction(1)
                target.options = {"crf": "18", "preset": "fast"}
            elif stream.type == "audio":
                rate = stream.codec_context.sample_rate
                layout = stream.codec_context.layout.name
                target = output.add_stream("aac", rate=rate)
                target.layout = layout
                target.bit_rate = stream.codec_context.bit_rate or 128000
                target.time_base = Fraction(1, rate)
                resamplers[stream.index] = av.AudioResampler(format="fltp", layout=layout, rate=rate)
            else:
                continue
            target.metadata.update(stream.metadata)
            target.disposition = stream.disposition
            streams.append(stream)
            mapping[stream.index] = target
        if not streams:
            raise ValueError("No supported streams available for the requested media range.")

        def audio_frame(frame, target):
            nonlocal count
            if frame.pts is None:
                raise ValueError("Cannot cut audio without timestamps.")
            rate = frame.sample_rate
            stamp = frame.pts * frame.time_base
            first = max(0, round((lower - stamp) * rate))
            last = min(frame.samples, round((upper - stamp) * rate))
            if last <= first:
                return
            values = frame.to_ndarray()[:, first:last].copy()
            clipped = av.AudioFrame.from_ndarray(values, format="fltp", layout=frame.layout.name)
            clipped.sample_rate = rate
            clipped.time_base = Fraction(1, rate)
            clipped.pts = max(0, round((stamp - lower) * rate) + first)
            for packet in target.encode(clipped):
                output.mux(packet)
            count += 1

        # Decode in demux order; every encoder receives monotonically increasing PTS.
        finished = set()
        for packet in original.demux(*streams):
            index = packet.stream.index
            if index in finished:
                continue
            target = mapping[index]
            for frame in packet.decode():
                if frame.pts is None or frame.time_base is None:
                    raise ValueError("Cannot cut media without frame timestamps.")
                stamp = frame.pts * frame.time_base
                if stamp >= upper:
                    finished.add(index)
                    break
                if packet.stream.type == "video":
                    if not lower <= stamp < upper:
                        continue
                    frame.pts = round((stamp - lower) / frame.time_base)
                    frame.pict_type = 0
                    for encoded in target.encode(frame):
                        output.mux(encoded)
                    count += 1
                else:
                    for converted in resamplers[index].resample(frame):
                        audio_frame(converted, target)
            if len(finished) == len(mapping):
                break
        for index, resampler in resamplers.items():
            for frame in resampler.resample(None):
                audio_frame(frame, mapping[index])
        for target in mapping.values():
            for packet in target.encode(None):
                output.mux(packet)
    if not count:
        raise ValueError("The selected range contains no decodable media.")
