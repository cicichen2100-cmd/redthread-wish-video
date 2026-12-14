"""Choose a source-only 3:2 window and map the original annotations into it."""
from __future__ import annotations

import math


def _origin(limit, length, target, intervals):
    """Keep higher-priority ranges before trying the next one. Never pad."""
    lo, hi = 0, limit - length
    for start, end in intervals:
        a = max(lo, math.ceil(end - length - 1e-7))
        b = min(hi, math.floor(start + 1e-7))
        if a <= b:
            lo, hi = a, b
    return max(lo, min(hi, round(target)))


def portrait_window(size, config, subject=None):
    """Fit one photo panel. A close-up may lose some hair, never add pixels."""
    w, h = size
    capacity = min(w // 3, h // 2)
    if not capacity:
        raise ValueError('A photo panel needs at least 3 by 2 source pixels.')

    def pixels(box):
        return [v * size[i % 2] for i, v in enumerate(box)]

    def span(box, axis):
        return box[axis + 2] - box[axis]

    head = pixels(config['head_box']) if 'head_box' in config else None
    face = pixels(config['face_box']) if 'face_box' in config else None
    body = pixels(config['upper_body_box']) if 'upper_body_box' in config else subject
    body = body or head or (0, 0, w, h)
    props = [pixels(box) for box in config.get('protected_boxes', [])]
    for key in ('anchor', 'subject_point'):
        if key in config:
            p = pixels(config[key])
            props.append(p + p)

    # Zoom distant subjects without stretching. Preserve the original framing
    # for ordinary landscape photos. A long lower body can leave the frame.
    top = min(b[1] for b in (body, head, subject) if b is not None)
    bottom = body[3]
    if 'upper_body_box' not in config:
        if head:
            bottom = min(bottom, head[1] + 3 * span(head, 1))
        elif span(body, 1) > 2.4 * span(body, 0):
            bottom = min(bottom, top + 1.8 * span(body, 0))
    shoulder_width = span(body, 0)
    demand = max(shoulder_width / 2.4, (bottom - top) / 1.78)
    if head:
        demand = max(demand, span(head, 0) / 2.7, span(head, 1) / 1.85)
    unit = min(capacity, max(1, math.ceil(demand)))
    if w >= h and unit >= .68 * capacity:
        unit = capacity
    # Include requested props where they can coexist with the head.
    core = head or face or [body[0], top, body[2], bottom]
    for box in props:
        needed = max((max(core[2], box[2]) - min(core[0], box[0])) / 3,
                     (max(core[3], box[3]) - min(core[1], box[1])) / 2)
        unit = max(unit, min(capacity, math.ceil(needed - 1e-7)))
    cw, ch = 3 * unit, 2 * unit

    def position(axis, length):
        ranges = []
        for box in (face, head):
            if box:
                ranges.append((box[axis], box[axis + 2]))
        if head and span(head, axis) > length:
            # If even the widest possible crop cannot hold the entire head,
            # keep the eyes, nose and mouth; ignore competing torso constraints.
            focus = face or head
            bias = .57 if axis == 1 and not face else .5
            target = focus[axis] + bias * span(focus, axis) - length / 2
        else:
            ranges.extend((b[axis], b[axis + 2]) for b in props)
            if axis == 0:
                ranges.append((body[0], body[2]))
                if subject:
                    ranges.append((subject[0], subject[2]))
                focus = head if head and shoulder_width > length else body
                target = (focus[0] + focus[2] - length) / 2
            else:
                ranges.extend(((top, bottom), (top, top)))
                target = top - .06 * ch
                if head and head[1] - top > .25 * ch:
                    target = head[1] - .06 * ch
        return _origin(size[axis], length, target, ranges)

    x, y = position(0, cw), position(1, ch)
    window = (x, y, x + cw, y + ch)
    if head and not contains_box(size, window, config['head_box']):
        return window, 'close-up'
    return window, 'unchanged' if window == (0, 0, w, h) else 'panel-3:2'


def contains_box(size, window, box):
    return all(window[i % 2] - 1e-7 <= v * size[i % 2] <= window[2 + i % 2] + 1e-7
               for i, v in enumerate(box))


def rebase_annotations(config, size, window):
    """Map only visible annotations. Discard off-screen anchors, never pin them."""
    extent = (window[2] - window[0], window[3] - window[1])

    def local(values):
        return [max(0., min(1., (v * size[i % 2] - window[i % 2]) / extent[i % 2]))
                for i, v in enumerate(values)]

    def visible(box):
        return box[0] < box[2] and box[1] < box[3]

    result = dict(config)
    for key in ('head_box', 'face_box', 'upper_body_box'):
        if key in config:
            box = local(config[key])
            if visible(box):
                result[key] = box
            else:
                result.pop(key)
    for key in ('anchor', 'subject_point'):
        if key in config:
            if contains_box(size, window, config[key]):
                result[key] = local(config[key])
            else:
                result.pop(key)
    if 'protected_boxes' in config:
        result['protected_boxes'] = [b for b in map(local, config['protected_boxes']) if visible(b)]
    return result


def portrait_push_in(canvas, boxes):
    """Limit the center zoom by the nearest protected edge in either panel."""
    width, height = canvas
    push = .022
    for l, t, r, b in boxes:
        # Four internal pixels absorb encoder-size rounding on small exports.
        push = min(push, 2 * (min(l, width - r) - 4) / width,
                   2 * (min(t, height - b) - 4) / height)
    return max(0.0, push)
