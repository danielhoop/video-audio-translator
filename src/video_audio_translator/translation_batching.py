"""Shared request sizing for Codex translation and correction."""


def translation_batch_size(texts, configured, backend):
    """Raise the configured size for short Codex passages, up to 32 automatically."""
    if backend != 'codex':
        return configured
    count = total = 0
    for text in texts:
        total += len(text) + 8
        count += 1
    if not count:
        return configured
    return max(configured, min(32, (1200 * count) // total))


def translation_batches(units, start, configured, backend, text_of, *, context=False):
    """Partition each Codex request by its own text length; never drop a unit."""
    offset = start
    while offset < len(units):
        if backend != 'codex':
            end = min(len(units), offset + configured)
        else:
            # Narration supplies the preceding sentence as an additional numbered input.
            limit = 31 if context else 32
            end, size = offset, 0
            while end < len(units) and end - offset < limit:
                cost = len(text_of(units[end])) + 8
                if end > offset and size + cost > 1200:
                    break
                size += cost
                end += 1
        yield offset, units[offset:end]
        offset = end
