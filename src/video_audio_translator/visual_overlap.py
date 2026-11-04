"""Bounded, deterministic per-frame textbox rearrangement."""

import math


MAX_AXIS_PASSES = 8


def intersection(left, right):
    return (min(left[2], right[2])-max(left[0], right[0]),
            min(left[3], right[3])-max(left[1], right[1]))


def components(count, edges):
    parents = list(range(count))

    def root(index):
        while parents[index] != index:
            parents[index] = parents[parents[index]]
            index = parents[index]
        return index

    for left, right in edges:
        parents[root(right)] = root(left)
    groups = {}
    for index in range(count):
        groups.setdefault(root(index), []).append(index)
    return list(groups.values())


def arrange_boxes(boxes, dimensions, font_sizes, minimum_font_size):
    """Repeat vertical/horizontal passes until stable, retaining original ordering.

    Geometry is in original frame pixels. Only overlapping pairs with the
    smaller intersection along the current axis join that pass's groups.
    Horizontal wins ties. Too-tall/wide groups shrink uniformly, including text.
    Revisit both axes after movement: resolving one collision can create another.
    Repeated states and eight passes per axis bound layouts that cannot settle.
    """
    originals = [list(box) for box in boxes]
    count = len(originals)
    width, height = dimensions
    if width <= 0 or height <= 0 or len(font_sizes) != count:
        raise ValueError("Textbox layout requires positive frame dimensions and matching font sizes.")
    if any(len(box) != 4 or any(not math.isfinite(value) for value in box)
           or box[2] <= box[0] or box[3] <= box[1] for box in originals):
        raise ValueError("Textbox layout requires finite, nonempty rectangles.")
    current = [box[:] for box in originals]
    scales = [1.0]*count
    # Both rankings are captured once, before either direction changes geometry.
    orders = {axis: sorted(range(count), key=lambda i: (originals[i][axis], originals[i][1-axis], i))
              for axis in (0, 1)}
    ranks = {axis: {index: rank for rank, index in enumerate(order)} for axis, order in orders.items()}
    related = []
    failed = {}
    pass_changes = []
    axis_passes = {0: 0, 1: 0}
    seen = set()
    # Revisit collisions introduced by movement, with at most eight passes per
    # direction so crowded/impossible layouts cannot keep moving indefinitely.
    for _ in range((MAX_AXIS_PASSES + 1) // 2):
        state = tuple(tuple(round(value, 9) for value in box) for box in current)
        if state in seen:
            break
        seen.add(state)
        for axis in (1, 0):
            limit = height if axis else width
            other = 1-axis
            for _ in range(min(2, MAX_AXIS_PASSES - axis_passes[axis])):
                axis_passes[axis] += 1
                edges = []
                for left in range(count):
                    for right in range(left+1, count):
                        dx, dy = intersection(current[left], current[right])
                        if dx > 0 and dy > 0 and (1 if dy < dx else 0) == axis:
                            edges.append((left, right))
                related.extend(edges)
                changes = 0
                for group in components(count, edges):
                    if len(group) == 1:
                        continue
                    if any(index in failed for index in group):
                        for index in group:
                            failed.setdefault(index, "connected to a group restored to original positions")
                        continue
                    ordered = sorted(group, key=ranks[axis].get)
                    before = [current[index][:] for index in group]
                    for position, index in enumerate(ordered):
                        box = current[index]
                        for preceding in ordered[:position]:
                            prior = current[preceding]
                            if (min(box[other+2], prior[other+2]) > max(box[other], prior[other])
                                    and box[axis] < prior[axis+2] and box[axis+2] > prior[axis]):
                                shift = prior[axis+2]-box[axis]
                                box[axis] += shift
                                box[axis+2] += shift
                    low = min(current[index][axis] for index in group)
                    high = max(current[index][axis+2] for index in group)
                    factor = min(1.0, limit/(high-low))
                    if any(font_sizes[index]*scales[index]*factor < minimum_font_size-1e-9 for index in group):
                        for index in group:
                            failed[index] = "fitting the group would shrink text below the minimum font size"
                        continue
                    if factor < 1:
                        origin = [min(current[index][coordinate] for index in group) for coordinate in (0, 1)]
                        for index in group:
                            current[index] = [origin[coordinate % 2] +
                                              (value-origin[coordinate % 2])*factor
                                              for coordinate, value in enumerate(current[index])]
                            scales[index] *= factor
                    excess = max(0, max(current[index][axis+2] for index in group)-limit)
                    for index in group:
                        current[index][axis] -= excess
                        current[index][axis+2] -= excess
                    changes += sum(current[index] != box for index, box in zip(group, before))
                pass_changes.append({"axis": "vertical" if axis else "horizontal",
                                     "pass": axis_passes[axis], "changed_boxes": changes})
        if not any(all(value > 0 for value in intersection(current[i], current[j]))
                   for i in range(count) for j in range(i+1, count)):
            break

    current = [[round(value) for value in box] for box in current]
    for index, box in enumerate(current):
        if (box[0] < 0 or box[1] < 0 or box[2] > width or box[3] > height
                or box[2] <= box[0] or box[3] <= box[1]):
            failed.setdefault(index, "rearranged box cannot fit inside the frame")
    # Restore only groups that cannot fit within the minimum-size limit.
    # Impossible or oscillating layouts may retain overlaps; do not discard text.
    for group in components(count, related):
        reason = next((failed[index] for index in group if index in failed), None)
        if reason:
            for index in group:
                failed.setdefault(index, reason)
                current[index], scales[index] = originals[index][:], 1.0
    return [{"original_bbox": original, "bbox": box, "scale": scale,
             "moved": box != original, "fallback_reason": failed.get(index)}
            for index, (original, box, scale) in enumerate(zip(originals, current, scales))], pass_changes


def erase_box(item, placement):
    box = item["layout"].get("erase_bbox")
    return placement["original_bbox"] if box is None and placement["moved"] else box


def arrange_patches(prepared, dimensions, minimum_font_size):
    """Add preserved target text only when the completed layout would cover it."""
    selected = {i for i, item in enumerate(prepared) if item.get("preserve_bbox") is None}
    passes = []
    while True:
        indices = sorted(selected)
        placements, changes = arrange_boxes(
            [prepared[i]["layout"]["bbox"] for i in indices], dimensions,
            [prepared[i]["layout"]["font_size"] for i in indices], minimum_font_size)
        passes.extend(changes)
        covered = [box for i, placement in zip(indices, placements)
                   for box in (placement["bbox"], erase_box(prepared[i], placement)) if box is not None]
        additions = {i for i, item in enumerate(prepared) if i not in selected
                     and any(all(v > 0 for v in intersection(item["preserve_bbox"], box))
                             for box in covered)}
        if not additions:
            return indices, placements, passes
        # Membership only grows: at most one new layout per preserved element.
        selected.update(additions)


def compose_patches(image, prepared, dimensions, minimum_font_size, *, layout_cache=None, in_place=False):
    """Erase moved source regions, then draw all relocated patches together.

    Call after sampling backgrounds on the unmodified frame. Prepared entries
    carry id, patch and layout. Neither cached patches nor saved track geometry
    are changed. Optional preserve_bbox marks original target-language text that
    only joins rendering if covered after layout. Review and export share the plan.
    """
    from PIL import Image, ImageDraw

    key = tuple((tuple(item["layout"]["bbox"]), item["layout"]["font_size"],
                 tuple(item["layout"].get("erase_bbox") or ()), tuple(item.get("preserve_bbox") or ()))
                for item in prepared)
    cache_key = (dimensions, minimum_font_size, key)
    plan = layout_cache.get(cache_key) if layout_cache is not None else None
    if plan is None:
        plan = arrange_patches(prepared, dimensions, minimum_font_size)
        if layout_cache is not None:
            layout_cache[cache_key] = plan
            while len(layout_cache) > 64:
                layout_cache.pop(next(iter(layout_cache)))
    indices, placements, passes = plan
    selected = set(indices)
    preserved_ids = [item["id"] for i, item in enumerate(prepared) if i not in selected]
    prepared = [prepared[i] for i in indices]
    # Export owns this decoded picture and has already sampled all backgrounds.
    # Preview callers retain copy-on-write behavior unless explicitly requested.
    result = image if in_place else image.copy()
    sx, sy = result.width/dimensions[0], result.height/dimensions[1]

    def scaled(box):
        return [round(box[0]*sx), round(box[1]*sy), round(box[2]*sx), round(box[3]*sy)]

    draw = ImageDraw.Draw(result)
    for item, placement in zip(prepared, placements):
        erased = erase_box(item, placement)
        if erased is not None:
            x0, y0, x1, y1 = scaled(erased)
            if x1 > x0 and y1 > y0:
                draw.rectangle((x0, y0, x1-1, y1-1), fill=tuple(item["layout"]["background"]))
    for item, placement in zip(prepared, placements):
        x0, y0, x1, y1 = scaled(placement["bbox"])
        size = max(1, x1-x0), max(1, y1-y0)
        patch = item["patch"]
        if patch.size != size:
            patch = patch.resize(size, Image.Resampling.LANCZOS)
        result.paste(patch, (x0, y0))
    diagnostics = {"passes": passes, "placements": [dict(placement, id=item["id"])
                                                  for item, placement in zip(prepared, placements)]}
    diagnostics["preserved_ids"] = preserved_ids
    diagnostics["remaining_overlaps"] = [
        [prepared[i]["id"], prepared[j]["id"]]
        for i in range(len(prepared)) for j in range(i+1, len(prepared))
        if all(value > 0 for value in intersection(placements[i]["bbox"], placements[j]["bbox"]))]
    return result, diagnostics
