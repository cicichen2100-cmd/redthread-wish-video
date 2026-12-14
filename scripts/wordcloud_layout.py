#!/usr/bin/env python3
"""Center-out radial Chinese word cloud layout fitted strictly inside a silhouette."""
from __future__ import annotations

from collections import deque
import json
import math
from pathlib import Path
from typing import Any

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_COPY = ROOT / 'assets/copy/wishes_2027.json'
DEFAULT_FONT_LIGHT = ROOT / 'assets/fonts/notosanssc/NotoSansSC-Light.ttf'
DEFAULT_FONT_BOLD = ROOT / 'assets/fonts/notosanssc/NotoSansSC-Bold.ttf'


def load_default_copy(path: Path = DEFAULT_COPY) -> dict[str, Any]:
    with path.open('r', encoding='utf-8') as handle:
        data = json.load(handle)
    if not isinstance(data.get('title'), str) or not isinstance(data.get('words'), list) or not data['words']:
        raise ValueError('Default wishes copy asset is incomplete.')
    return data


def _hex_to_rgba(color: str, alpha: int = 255) -> tuple[int, int, int, int]:
    text = color.strip().lstrip('#')
    if len(text) != 6:
        raise ValueError(f'Expected #RRGGBB color, got {color!r}')
    return (int(text[0:2], 16), int(text[2:4], 16), int(text[4:6], 16), alpha)


def _contiguous_runs(row_values: list[int], min_len: int) -> list[tuple[int, int]]:
    runs: list[tuple[int, int]] = []
    start: int | None = None
    for x, value in enumerate(row_values):
        if value:
            if start is None:
                start = x
        elif start is not None:
            if x - start >= min_len:
                runs.append((start, x))
            start = None
    if start is not None and len(row_values) - start >= min_len:
        runs.append((start, len(row_values)))
    return runs


def _band_runs(mask: Image.Image, y_top: int, y_bottom: int, min_len: int) -> list[tuple[int, int]]:
    """Find horizontal spans [x0, x1) where every pixel in [y_top, y_bottom) is opaque."""
    w, h = mask.size
    y0 = max(0, y_top)
    y1 = min(h, y_bottom)
    if y1 <= y0:
        return []
    strip = mask.crop((0, y0, w, y1))
    data = strip.tobytes()
    band_h = y1 - y0
    ok = [1] * w
    for row_idx in range(band_h):
        offset = row_idx * w
        for x in range(w):
            if ok[x] and data[offset + x] < 200:
                ok[x] = 0
    return _contiguous_runs(ok, min_len)


def _measure_text(font: ImageFont.FreeTypeFont, text: str) -> tuple[int, int, tuple[int, int, int, int]]:
    bbox = font.getbbox(text)
    if bbox is None:
        return 1, 1, (0, 0, 1, 1)
    return max(1, bbox[2] - bbox[0]), max(1, bbox[3] - bbox[1]), bbox


def _render_text_patch(text: str, font: ImageFont.FreeTypeFont, color_rgba: tuple[int, int, int, int]) -> Image.Image:
    w, h, bbox = _measure_text(font, text)
    pad = 4
    im = Image.new('RGBA', (w + pad * 2, h + pad * 2), (0, 0, 0, 0))
    draw = ImageDraw.Draw(im)
    draw.text((pad - bbox[0], pad - bbox[1]), text, font=font, fill=color_rgba)
    return im


def _find_title_anchor(
    eroded: Image.Image,
    bbox: tuple[int, int, int, int],
    head_box_panel: list[float] | None,
    title_w: int,
    title_h: int,
) -> tuple[int, int, tuple[int, int]] | None:
    """Choose a visually balanced chest/mid-silhouette anchor for the bold center title."""
    sil_left, sil_top, sil_right, sil_bottom = bbox
    sil_h = sil_bottom - sil_top
    if sil_h < title_h + 12:
        return None
    # Reference sits ~57-60% down from top of silhouette (neck / upper chest).
    preferred_y = sil_top + sil_h * 0.58
    if head_box_panel is not None:
        # Bias gently below the head center / near chin-to-chest zone while staying inside silhouette.
        chin_y = head_box_panel[3]
        preferred_y = max(sil_top + sil_h * 0.44, min(sil_bottom - sil_h * 0.25, chin_y + sil_h * 0.08))
    # Compute horizontal silhouette centroid so the title feels balanced.
    hist_x_sum = 0
    hist_cnt = 0
    step = 4
    px = eroded.load()
    for y in range(sil_top, sil_bottom, step):
        for x in range(sil_left, sil_right, step):
            if px[x, y] >= 200:
                hist_x_sum += x
                hist_cnt += 1
    centroid_x = (hist_x_sum / hist_cnt) if hist_cnt else (sil_left + sil_right) / 2.0

    best = None
    min_y = max(sil_top + title_h, int(sil_top + sil_h * 0.28))
    max_y = min(sil_bottom - title_h, int(sil_bottom - sil_h * 0.18))
    if max_y < min_y:
        min_y, max_y = sil_top + title_h // 2 + 4, sil_bottom - title_h // 2 - 4
    half_h = max(4, title_h // 2 + 3)
    min_span = title_w + 16
    for y in range(min_y, max_y + 1, 4):
        runs = _band_runs(eroded, y - half_h, y + half_h, min_span)
        for x0, x1 in runs:
            span_w = x1 - x0
            mid_x = (x0 + x1) / 2.0
            # Target center close to span midpoint, softly nudged toward centroid if inside span
            cx = max(x0 + title_w / 2.0 + 8, min(x1 - title_w / 2.0 - 8, 0.72 * mid_x + 0.28 * centroid_x))
            # Score: prefer near preferred_y, wide comfortable row, and close to silhouette centroid
            dist_y = abs(y - preferred_y) / max(1.0, sil_h)
            width_bonus = min(1.0, span_w / max(1.0, title_w * 2.4))
            dist_x = abs(cx - centroid_x) / max(1.0, sil_right - sil_left)
            score = dist_y * 1.45 + dist_x * 0.35 - width_bonus * 0.35
            if best is None or score < best[0]:
                best = (score, round(cx), y, (x0, x1))
    if best is None:
        return None
    return best[1], best[2], best[3]


def _pack_for_size(
    eroded: Image.Image,
    bbox: tuple[int, int, int, int],
    head_box_panel: list[float] | None,
    title: str,
    words: list[str],
    bold_font_path: Path,
    light_font_path: Path,
    word_size: int,
) -> dict[str, Any] | None:
    title_size = max(word_size + 4, round(word_size * 1.24))
    word_font = ImageFont.truetype(str(light_font_path), word_size)
    title_font = ImageFont.truetype(str(bold_font_path), title_size)
    title_w, title_h, _ = _measure_text(title_font, title)
    anchor = _find_title_anchor(eroded, bbox, head_box_panel, title_w, title_h)
    if anchor is None:
        return None
    center_x, center_y, center_span = anchor

    row_pitch = max(word_size + 4, round(word_size * 1.3125))
    word_gap_pref = max(10, round(word_size * 1.05))
    word_gap_min = max(7, round(word_size * 0.65))
    title_gap = max(16, round(word_size * 1.25))

    word_metrics = []
    for idx, word in enumerate(words):
        ww, wh, _ = _measure_text(word_font, word)
        word_metrics.append((idx, word, ww, wh))
    min_word_w = min(m[2] for m in word_metrics)
    half_h = max(4, round(word_size * 0.48))

    sil_top, sil_bottom = bbox[1], bbox[3]
    # Build uniform vertical grid anchored on center_y
    k_min = -math.floor((center_y - (sil_top + half_h + 2)) / row_pitch)
    k_max = math.floor(((sil_bottom - half_h - 2) - center_y) / row_pitch)

    # Each slot span represents an available horizontal segment on a row
    spans: list[dict[str, Any]] = []
    title_left = round(center_x - title_w / 2.0)
    title_right = title_left + title_w

    for k in range(k_min, k_max + 1):
        y = center_y + k * row_pitch
        if y - half_h < 2 or y + half_h >= eroded.height - 2:
            continue
        runs = _band_runs(eroded, y - half_h, y + half_h, min_word_w)
        if not runs:
            continue
        if k == 0:
            # Split around center title on row k=0
            for x0, x1 in runs:
                if x0 <= title_left and title_right <= x1:
                    if title_left - title_gap - x0 >= min_word_w:
                        spans.append({
                            'k': k, 'y': y, 'x0': x0, 'x1': title_left - title_gap,
                            'kind': 'center-left', 'anchor_x': title_left - title_gap,
                            'items': deque(), 'used_w': 0, 'left_ext': 0.0, 'right_ext': 0.0,
                        })
                    if x1 - (title_right + title_gap) >= min_word_w:
                        spans.append({
                            'k': k, 'y': y, 'x0': title_right + title_gap, 'x1': x1,
                            'kind': 'center-right', 'anchor_x': title_right + title_gap,
                            'items': deque(), 'used_w': 0, 'left_ext': 0.0, 'right_ext': 0.0,
                        })
                elif x1 <= title_left - title_gap:
                    spans.append({
                        'k': k, 'y': y, 'x0': x0, 'x1': x1,
                        'kind': 'center-left', 'anchor_x': x1,
                        'items': deque(), 'used_w': 0, 'left_ext': 0.0, 'right_ext': 0.0,
                    })
                elif x0 >= title_right + title_gap:
                    spans.append({
                        'k': k, 'y': y, 'x0': x0, 'x1': x1,
                        'kind': 'center-right', 'anchor_x': x0,
                        'items': deque(), 'used_w': 0, 'left_ext': 0.0, 'right_ext': 0.0,
                    })
        else:
            for x0, x1 in runs:
                ax = max(x0, min(x1, center_x))
                spans.append({
                    'k': k, 'y': y, 'x0': x0, 'x1': x1,
                    'kind': 'normal', 'anchor_x': ax,
                    'items': deque(), 'used_w': 0, 'left_ext': 0.0, 'right_ext': 0.0,
                })

    if not spans:
        return None

    # Center-out radial packing: place words in exact priority order (#1 快乐, #2 健康, #3 做自己, ...)
    # symmetrically outward around (center_x, center_y) so core words stay closest to the center title!
    placed_count = 0
    for idx, word, ww, wh in word_metrics:
        best_choice = None
        for s_idx, sp in enumerate(spans):
            avail = sp['x1'] - sp['x0']
            count = len(sp['items'])
            needed = sp['used_w'] + (word_gap_min if count > 0 else 0) + ww
            if needed > avail:
                continue
            if sp['kind'] == 'center-left':
                cand_cx = sp['x1'] - (sp['used_w'] + (word_gap_pref if count > 0 else 0) + ww / 2.0)
                sides = [('left', cand_cx)]
            elif sp['kind'] == 'center-right':
                cand_cx = sp['x0'] + (sp['used_w'] + (word_gap_pref if count > 0 else 0) + ww / 2.0)
                sides = [('right', cand_cx)]
            else:
                if count == 0:
                    # First word on this row anchors right above/below center_x (clamped inside span)
                    cluster_mid = max(sp['x0'] + ww / 2.0, min(sp['x1'] - ww / 2.0, sp['anchor_x']))
                    sides = [('center', cluster_mid)]
                else:
                    # Grow symmetrically left and right from the row's anchor so early words stay central!
                    left_cx = sp['anchor_x'] - sp['left_ext'] - word_gap_pref - ww / 2.0
                    right_cx = sp['anchor_x'] + sp['right_ext'] + word_gap_pref + ww / 2.0
                    sides = []
                    # Check span slack on each side so the centered final row stays balanced
                    if left_cx - ww / 2.0 >= sp['x0'] - word_size * 1.5:
                        sides.append(('left', max(sp['x0'] + ww / 2.0, left_cx)))
                    if right_cx + ww / 2.0 <= sp['x1'] + word_size * 1.5:
                        sides.append(('right', min(sp['x1'] - ww / 2.0, right_cx)))
                    if not sides:
                        sides = [('left', max(sp['x0'] + ww / 2.0, left_cx)),
                                 ('right', min(sp['x1'] - ww / 2.0, right_cx))]
            for side, cand_cx in sides:
                dist = math.hypot((cand_cx - center_x) * 0.90, sp['y'] - center_y)
                # Tiny tie-break favoring balanced left/right growth
                imbalance = abs(sp['left_ext'] - sp['right_ext']) * 0.04 if sp['kind'] == 'normal' else 0.0
                score = dist + imbalance
                if best_choice is None or score < best_choice[0]:
                    best_choice = (score, s_idx, side)
        if best_choice is None:
            continue
        _, s_idx, side = best_choice
        sp = spans[s_idx]
        if side == 'center':
            sp['items'].append((idx, word, ww, wh))
            sp['left_ext'] = ww / 2.0
            sp['right_ext'] = ww / 2.0
        elif side == 'left':
            sp['items'].appendleft((idx, word, ww, wh))
            sp['left_ext'] += (word_gap_pref if len(sp['items']) > 1 else 0) + ww
        else:
            sp['items'].append((idx, word, ww, wh))
            sp['right_ext'] += (word_gap_pref if len(sp['items']) > 1 else 0) + ww
        sp['used_w'] += ww + (word_gap_min if len(sp['items']) > 1 else 0)
        placed_count += 1

    # Compute final balanced pixel coordinates for every placed word
    placements: list[dict[str, Any]] = []
    for sp in spans:
        items = list(sp['items'])
        if not items:
            continue
        n = len(items)
        sum_w = sum(it[2] for it in items)
        avail = sp['x1'] - sp['x0']
        if n == 1:
            gap = 0.0
        else:
            max_gap = (avail - sum_w) / (n - 1)
            # Clean visual breathing room matching reference (1.0–1.28x word_size when space permits)
            gap = max(float(word_gap_min), min(word_size * 1.28, max_gap))
            if max_gap < word_gap_pref:
                gap = max(float(word_gap_min), max_gap)
        total_w = sum_w + gap * (n - 1)
        if sp['kind'] == 'center-left':
            # Right-align neatly beside the center title
            x_cursor = sp['x1'] - total_w
        elif sp['kind'] == 'center-right':
            # Left-align neatly beside the center title
            x_cursor = float(sp['x0'])
        else:
            # Horizontally center inside the silhouette span (exact reference look!)
            x_cursor = sp['x0'] + (avail - total_w) / 2.0

        for idx, word, ww, wh in items:
            wx = round(x_cursor)
            wy = round(sp['y'] - wh / 2.0)
            cx = wx + ww / 2.0
            cy = sp['y']
            rdist = math.hypot((cx - center_x) * 0.90, cy - center_y)
            placements.append({
                'priority': idx,
                'text': word,
                'x': wx,
                'y': wy,
                'width': ww,
                'height': wh,
                'center': [round(cx, 1), round(cy, 1)],
                'row_k': sp['k'],
                'radial_dist': round(rdist, 2),
            })
            x_cursor += ww + gap

    # Sort placed words radially outward from center title for the pop-in animation!
    # Smooth radial ring order with priority tie-break keeps core wishes (#1 快乐, #2 健康, ...) first.
    ring_step = max(8.0, word_size * 0.65)
    placements.sort(key=lambda item: (round(item['radial_dist'] / ring_step), item['priority']))

    return {
        'word_size': word_size,
        'title_size': title_size,
        'row_pitch': row_pitch,
        'title': {
            'text': title,
            'x': title_left,
            'y': round(center_y - title_h / 2.0),
            'width': title_w,
            'height': title_h,
            'center': [center_x, center_y],
            'span': list(center_span),
        },
        'words': placements,
        'placed_count': placed_count,
        'total_words': len(words),
        'all_fit': placed_count == len(words),
        'rows_used': len({p['row_k'] for p in placements}),
    }


def compute_wordcloud_layout(
    alpha: Image.Image,
    bbox: tuple[int, int, int, int],
    title: str,
    words: list[str],
    bold_font_path: Path = DEFAULT_FONT_BOLD,
    light_font_path: Path = DEFAULT_FONT_LIGHT,
    head_box_panel: list[float] | None = None,
    min_word_size: int = 16,
    max_word_size: int = 30,
) -> dict[str, Any]:
    """Find the largest readable Chinese font size that packs all words cleanly inside the silhouette."""
    # Erode silhouette inward so glyphs never touch or bleed across the silhouette contour
    margin_kernel = 11  # ~5px inward margin on 1200x800 (crisp edge fit matching reference)
    eroded = alpha.point(lambda p: 255 if p >= 180 else 0).filter(ImageFilter.MinFilter(margin_kernel))
    if eroded.getbbox() is None:
        eroded = alpha.point(lambda p: 255 if p >= 160 else 0).filter(ImageFilter.MinFilter(7))

    best_partial = None
    # Reference 720x960 word size is 16px -> 26.7px on 1200x1600.
    # Search downward from max_word_size (30 -> 16) and select the largest size where ALL words fit!
    for size in range(max_word_size, min_word_size - 1, -1):
        layout = _pack_for_size(eroded, bbox, head_box_panel, title, words, bold_font_path, light_font_path, size)
        if layout is None:
            continue
        if layout['all_fit']:
            return layout
        if best_partial is None or (layout['placed_count'], layout['word_size']) > (best_partial['placed_count'], best_partial['word_size']):
            best_partial = layout

    # Second pass with slightly gentler erosion (5px margin) if silhouette is very narrow
    eroded_soft = alpha.point(lambda p: 255 if p >= 150 else 0).filter(ImageFilter.MinFilter(9))
    for size in range(min(24, max_word_size), max(13, min_word_size - 2) - 1, -1):
        layout = _pack_for_size(eroded_soft, bbox, head_box_panel, title, words, bold_font_path, light_font_path, size)
        if layout is None:
            continue
        if layout['all_fit']:
            return layout
        if best_partial is None or (layout['placed_count'], layout['word_size']) > (best_partial['placed_count'], best_partial['word_size']):
            best_partial = layout

    if best_partial is None or best_partial['placed_count'] < min(12, len(words)):
        raise ValueError('WORDCLOUD_DOES_NOT_FIT: The upper silhouette does not have enough interior area for the word cloud.')
    return best_partial


def build_render_layers(
    layout: dict[str, Any],
    panel_size: tuple[int, int],
    upper_alpha: Image.Image,
    title_color: str,
    word_color: str,
    bold_font_path: Path = DEFAULT_FONT_BOLD,
    light_font_path: Path = DEFAULT_FONT_LIGHT,
    fps: int = 24,
    duration: float = 19.5,
    start_time: float = 1.292,
    end_time: float = 17.667,
) -> tuple[Image.Image, list[dict[str, Any]]]:
    """Render the static center title layer and timed word patches, strictly clipped to upper_alpha."""
    bold_font = ImageFont.truetype(str(bold_font_path), layout['title_size'])
    light_font = ImageFont.truetype(str(light_font_path), layout['word_size'])
    title_rgba = _hex_to_rgba(title_color, 255)
    word_rgba = _hex_to_rgba(word_color, 255)

    # Render center title on full upper panel, clipped strictly to silhouette alpha
    title_layer = Image.new('RGBA', panel_size, (0, 0, 0, 0))
    tinfo = layout['title']
    tpatch = _render_text_patch(tinfo['text'], bold_font, title_rgba)
    title_layer.alpha_composite(tpatch, (tinfo['x'] - 4, tinfo['y'] - 4))
    title_layer.putalpha(ImageChops.multiply(title_layer.getchannel('A'), upper_alpha))

    # Build timed pop-in schedule matching reference video (1.292s .. 17.667s at 24fps)
    total_frames = max(1, round(duration * fps))
    words = layout['words']
    n = len(words)
    events: list[dict[str, Any]] = []
    for idx, item in enumerate(words):
        if n <= 1:
            t_sec = start_time
        else:
            t_sec = start_time + idx * (end_time - start_time) / (n - 1)
        frame_idx = max(1, min(total_frames - 2, round(t_sec * fps)))
        patch = _render_text_patch(item['text'], light_font, word_rgba)
        px = item['x'] - 4
        py = item['y'] - 4
        # Clip patch alpha against upper_alpha crop so zero edge pixel leaks outside silhouette
        crop_x0 = max(0, px)
        crop_y0 = max(0, py)
        crop_x1 = min(panel_size[0], px + patch.width)
        crop_y1 = min(panel_size[1], py + patch.height)
        if crop_x1 <= crop_x0 or crop_y1 <= crop_y0:
            continue
        sub_patch = patch.crop((crop_x0 - px, crop_y0 - py, crop_x1 - px, crop_y1 - py))
        sub_mask = upper_alpha.crop((crop_x0, crop_y0, crop_x1, crop_y1))
        sub_patch.putalpha(ImageChops.multiply(sub_patch.getchannel('A'), sub_mask))
        events.append({
            'index': idx + 1,
            'text': item['text'],
            'frame': frame_idx,
            'time': round(frame_idx / fps, 4),
            'position': [crop_x0, crop_y0],
            'patch': sub_patch,
        })
    return title_layer, events
