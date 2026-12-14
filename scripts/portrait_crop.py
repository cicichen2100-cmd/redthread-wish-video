"""Plan the portrait photo window in oriented source pixels, before layout."""
from __future__ import annotations

import math


def portrait_window(size, config, subject=None):
    """Fit one 3:2 panel. Keep more height if a protected region cannot fit."""
    w, h = size
    full = (0, 0, w, h)
    if w >= h or w < 3:
        return full, 'unchanged'

    def pixels(box):
        return [v * size[i % 2] for i, v in enumerate(box)]

    head = pixels(config['head_box']) if 'head_box' in config else None
    body = pixels(config['upper_body_box']) if 'upper_body_box' in config else subject
    if body is None:
        return full, 'await-mask'
    # With no head annotation, keep the entire selected foreground.
    if head is None and subject is not None:
        body = [min(body[0], subject[0]), min(body[1], subject[1]),
                max(body[2], subject[2]), max(body[3], subject[3])]
    top = min(body[1], head[1] if head else h, subject[1] if subject else h)
    bottom = max(body[3], head[3] if head else 0)
    # A long torso may extend past the seam. Never reduce the head to force a fit.
    chest = min(bottom, head[3] + .45 * (head[3] - head[1])) if head else bottom
    keep = [[body[0], top, body[2], chest]]
    if head:
        keep.append(head)
    if subject:
        # Keep shoulder and prop width even when zooming in on a distant subject.
        keep.append([subject[0], top, subject[2], top])
    keep.extend(pixels(box) for box in config.get('protected_boxes', []))
    for key in ('anchor', 'subject_point'):
        if key in config:
            x, y = pixels(config[key])
            keep.append([x, y, x, y])

    left, high = min(r[0] for r in keep), min(r[1] for r in keep)
    right, low = max(r[2] for r in keep), max(r[3] for r in keep)
    # Integer multiples avoid stretching odd-width phone photos. Allow room above
    # the hair for the final 2.2% push-in and at the sides for the red thread.
    unit = min(w // 3, math.ceil(max((right - left) / (3 * .80),
                                    (max(bottom, low) - high) / (2 * .89))))
    cw, ch = 3 * unit, 2 * unit
    # Keep a complete waist if that only means giving up some headroom.
    pad_x = math.ceil(.02 * cw)
    pad_y = min(math.ceil(.06 * ch), max(0, ch - math.ceil(max(bottom, low) - high)))
    if bottom - high > ch:
        pad_y = math.ceil(.06 * ch)
    xmin = max(0, math.ceil(min(w, right + pad_x)) - cw)
    xmax = min(w - cw, math.floor(max(0, left - pad_x)))
    ymax = min(h - ch, math.floor(max(0, high - pad_y)))
    ymin = max(0, math.ceil(low) - ch)
    if xmin > xmax or ymin > ymax:
        # Tight selfies or widely separated protected details: remove only
        # surplus vertical background. The existing fit/fill stage handles gaps.
        y0 = max(0, math.floor(high - .06 * ch))
        y1 = min(h, math.ceil(max(low, bottom) + .04 * ch))
        return (0, y0, w, y1), 'protected-fit'
    cx = (body[0] + body[2]) / 2
    x0 = min(xmax, max(xmin, round(cx - cw / 2)))
    # Prefer a full waist when available, then the largest safe chest crop.
    target = max(round(high - .065 * ch), math.ceil(bottom) - ch)
    y0 = min(ymax, max(ymin, target))
    return (x0, y0, x0 + cw, y0 + ch), 'panel-3:2'


def rebase_annotations(config, size, window):
    """Map normalized annotations once. Preserve the original brief for retries."""
    x, y, right, bottom = window
    extent = (right - x, bottom - y)

    def local(values):
        out = []
        for i, v in enumerate(values):
            axis = i % 2
            coord = (v * size[axis] - window[axis]) / extent[axis]
            out.append(max(0.0, min(1.0, coord)))
        return out

    result = dict(config)
    for key in ('head_box', 'upper_body_box', 'anchor', 'subject_point'):
        if key in config:
            result[key] = local(config[key])
    if 'protected_boxes' in config:
        result['protected_boxes'] = [local(box) for box in config['protected_boxes']]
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
