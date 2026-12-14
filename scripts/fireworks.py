#!/usr/bin/env python3
"""Restrained, editorial New Year fireworks rendered behind the upper silhouette."""
from __future__ import annotations

import math
import random
from typing import Any

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageStat


# Warm editorial gold / amber-champagne / soft crimson-gold palettes harmonized with
# the warm cream silhouette (#FCF4E0), ivory paper (#EDE5D3), and crimson text (#8E3C34).
PALETTES = [
    {
        'name': 'warm-champagne-gold',
        'core': (255, 250, 232),
        'mid': (247, 206, 126),
        'tip': (222, 152, 82),
        'glow': (240, 184, 96),
    },
    {
        'name': 'rose-amber-gold',
        'core': (255, 246, 234),
        'mid': (244, 186, 140),
        'tip': (210, 118, 92),
        'glow': (232, 154, 114),
    },
    {
        'name': 'soft-ivory-gold',
        'core': (255, 252, 238),
        'mid': (242, 214, 152),
        'tip': (214, 166, 100),
        'glow': (234, 194, 124),
    },
]


def _clearance_score(bg_mask: Image.Image, cx: int, cy: int, radius: int) -> float:
    """Fraction of pixels inside a box around (cx, cy) that are open background (outside silhouette)."""
    w, h = bg_mask.size
    x0 = max(0, cx - radius)
    y0 = max(0, cy - radius)
    x1 = min(w, cx + radius)
    y1 = min(h, cy + radius)
    if x1 <= x0 or y1 <= y0:
        return 0.0
    crop = bg_mask.crop((x0, y0, x1, y1))
    hist = crop.histogram()
    total = max(1, (x1 - x0) * (y1 - y0))
    return sum(hist[200:]) / total


def _local_luma(photo: Image.Image, cx: int, cy: int, radius: int = 90) -> float:
    w, h = photo.size
    crop = photo.crop((max(0, cx - radius), max(0, cy - radius), min(w, cx + radius), min(h, cy + radius))).convert('L')
    return float(ImageStat.Stat(crop).mean[0])


def plan_fireworks(
    upper_photo: Image.Image,
    upper_alpha: Image.Image,
    seed: int = 29,
    duration: float = 19.5,
) -> list[dict[str, Any]]:
    """Choose 3 naturally staggered, restrained firework bursts in open upper-panel background pockets."""
    w, h = upper_alpha.size
    bg_mask = ImageChops.invert(upper_alpha.point(lambda v: 255 if v >= 40 else 0))
    rng = random.Random(f'redthread-fireworks:{seed}')

    # Scan open background sky/corners in upper 62% of the panel, keeping clear of canvas edges
    candidates: list[tuple[float, int, int]] = []
    for y in range(110, int(h * 0.58), 28):
        for x in range(125, w - 125, 32):
            if bg_mask.getpixel((x, y)) < 200:
                continue
            c_wide = _clearance_score(bg_mask, x, y, 145)
            c_mid = _clearance_score(bg_mask, x, y, 90)
            c_core = _clearance_score(bg_mask, x, y, 48)
            if c_core < 0.78:
                continue
            # Reward spacious open sky pockets & comfortable distance from outer canvas border
            edge_x = min(x, w - x) / (w * 0.22)
            edge_bonus = min(1.0, edge_x) * 0.25
            sky_bias = 1.0 - abs(y - h * 0.28) / (h * 0.45)
            score = c_wide * 1.35 + c_mid * 0.85 + c_core * 0.45 + edge_bonus + sky_bias * 0.30
            candidates.append((score, x, y))

    candidates.sort(key=lambda item: -item[0])

    # Select 3 naturally staggered bursts: largest in widest sky pocket, second on opposite side at
    # a distinct height, third smaller distant accent at a distinct height.
    chosen_centers: list[tuple[int, int, float]] = []
    if candidates:
        s0, x0, y0 = candidates[0]
        chosen_centers.append((x0, y0, s0))
        first_side = 'left' if x0 < w * 0.5 else 'right'

        def pick_next(prefer_opposite: bool, min_dist: float, min_dy: float):
            pool = [
                c for c in candidates
                if all(math.hypot(c[1] - px, c[2] - py) >= min_dist for px, py, _ in chosen_centers)
            ]
            if prefer_opposite:
                opp = [c for c in pool if ('left' if c[1] < w * 0.5 else 'right') != first_side]
                if opp:
                    pool = opp
            staggered = [c for c in pool if all(abs(c[2] - py) >= min_dy for _, py, _ in chosen_centers)]
            if staggered:
                return staggered[0]
            return pool[0] if pool else None

        c2 = pick_next(prefer_opposite=True, min_dist=280, min_dy=45)
        if c2 is not None:
            chosen_centers.append((c2[1], c2[2], c2[0]))
        c3 = pick_next(prefer_opposite=False, min_dist=215, min_dy=55)
        if c3 is not None:
            chosen_centers.append((c3[1], c3[2], c3[0]))

    if not chosen_centers:
        chosen_centers = [(int(w * 0.80), int(h * 0.24), 0.5), (int(w * 0.16), int(h * 0.32), 0.5)]

    # Staggered finale: blooms softly as final words complete (~16.35s) and dissolves gently before 19.50s
    specs = [
        {'t_start': max(15.8, duration - 3.15), 'dur': 2.35, 'radius': 138.0, 'rays': 32, 'inner': 16, 'gravity': 44.0, 'peak': 0.78, 'palette': PALETTES[0]},
        {'t_start': max(16.4, duration - 2.40), 'dur': 2.15, 'radius': 106.0, 'rays': 26, 'inner': 12, 'gravity': 34.0, 'peak': 0.70, 'palette': PALETTES[1]},
        {'t_start': max(17.0, duration - 1.75), 'dur': 1.70, 'radius': 84.0,  'rays': 22, 'inner': 10, 'gravity': 26.0, 'peak': 0.62, 'palette': PALETTES[2]},
    ]

    bursts: list[dict[str, Any]] = []
    for idx, (cx, cy, _) in enumerate(chosen_centers[:len(specs)]):
        spec = specs[idx]
        luma = _local_luma(upper_photo, cx, cy)
        rays = []
        for i in range(spec['rays']):
            base_angle = (2.0 * math.pi * i) / spec['rays']
            angle = base_angle + rng.uniform(-0.055, 0.055)
            speed = rng.uniform(0.84, 1.08)
            phase = rng.uniform(0.0, 2.0 * math.pi)
            rays.append({'angle': angle, 'speed': speed, 'ring': 'outer', 'phase': phase})
        for i in range(spec['inner']):
            base_angle = (2.0 * math.pi * i) / spec['inner'] + (math.pi / spec['inner'])
            angle = base_angle + rng.uniform(-0.075, 0.075)
            speed = rng.uniform(0.45, 0.62)
            phase = rng.uniform(0.0, 2.0 * math.pi)
            rays.append({'angle': angle, 'speed': speed, 'ring': 'inner', 'phase': phase})

        bursts.append({
            'id': idx + 1,
            'center': [cx, cy],
            't_start': round(spec['t_start'], 3),
            't_end': round(min(duration, spec['t_start'] + spec['dur']), 3),
            'dur': spec['dur'],
            'radius': spec['radius'],
            'gravity': spec['gravity'],
            'peak_alpha': spec['peak'],
            'local_luma': round(luma, 1),
            'palette': spec['palette'],
            'rays': rays,
        })
    return bursts


def _lerp_rgb(a: tuple[int, int, int], b: tuple[int, int, int], t: float) -> tuple[int, int, int]:
    t = max(0.0, min(1.0, t))
    return (
        round(a[0] + (b[0] - a[0]) * t),
        round(a[1] + (b[1] - a[1]) * t),
        round(a[2] + (b[2] - a[2]) * t),
    )


def render_fireworks_overlay(
    bursts: list[dict[str, Any]],
    t_sec: float,
    panel_size: tuple[int, int],
    inv_upper_alpha: Image.Image,
) -> Image.Image | None:
    """Render delicate editorial willow/chrysanthemum sparks at t_sec, strictly behind upper silhouette."""
    active = [b for b in bursts if b['t_start'] <= t_sec < b['t_end']]
    if not active:
        return None

    w, h = panel_size
    crisp = Image.new('RGBA', (w, h), (0, 0, 0, 0))
    glow_layer = Image.new('RGBA', (w // 2, h // 2), (0, 0, 0, 0))
    draw = ImageDraw.Draw(crisp)
    gdraw = ImageDraw.Draw(glow_layer)

    for burst in active:
        u = (t_sec - burst['t_start']) / max(0.001, burst['dur'])
        if u <= 0.0 or u >= 1.0:
            continue

        cx, cy = burst['center']
        radius = burst['radius']
        grav = burst['gravity']
        pal = burst['palette']
        bright_bg = burst['local_luma'] >= 130.0

        # Adapt gently to background brightness: rich warm gold-amber stays visible yet restrained
        # over daytime clouds, while champagne-ivory stays delicate on dark indoor/night walls.
        peak = burst['peak_alpha'] * (1.08 if bright_bg else 0.94)
        mid_col = _lerp_rgb(pal['mid'], pal['tip'], 0.45) if bright_bg else pal['mid']
        tip_col = _lerp_rgb(pal['tip'], (182, 108, 52), 0.38) if bright_bg else pal['tip']
        core_col = _lerp_rgb(pal['core'], pal['mid'], 0.25) if bright_bg else pal['core']
        glow_col = _lerp_rgb(pal['glow'], (214, 146, 70), 0.35) if bright_bg else pal['glow']

        # Graceful bloom & slow dissolve envelope
        fade_in = min(1.0, u / 0.09)
        fade_out = 1.0 if u < 0.36 else max(0.0, ((1.0 - u) / 0.64) ** 1.65)
        env = fade_in * fade_out * peak
        if env <= 0.01:
            continue

        # Soft initial center glow (fades quickly)
        if u < 0.30:
            flash_k = (1.0 - u / 0.30) ** 1.5
            gr = (16.0 + 20.0 * u) * 0.5
            ga = int(round(255 * env * 0.38 * flash_k))
            if ga > 2:
                gdraw.ellipse((cx * 0.5 - gr, cy * 0.5 - gr, cx * 0.5 + gr, cy * 0.5 + gr), fill=(*glow_col, ga))

        # Whisper-soft ambient halo behind the delicate rays
        ease_now = 1.0 - (1.0 - u) ** 2.35
        crown_r = radius * ease_now * 0.46
        crown_a = int(round(255 * env * (0.19 if bright_bg else 0.14)))
        if crown_a > 2 and crown_r > 4:
            hy_halo = cy + grav * (u ** 2.1) * 0.45
            gdraw.ellipse(
                (cx * 0.5 - crown_r, hy_halo * 0.5 - crown_r,
                 cx * 0.5 + crown_r, hy_halo * 0.5 + crown_r),
                fill=(*glow_col, crown_a),
            )

        # Keep graceful willow arc length proportional to expansion so rays never shrink to bare dots!
        tail_frac = 0.22 + 0.54 * (u ** 1.15)  # tail starts near center early, gracefully trails outward
        seg_count = 6

        for ray in burst['rays']:
            angle = ray['angle']
            spd = ray['speed']
            cos_a = math.cos(angle)
            sin_a = math.sin(angle)
            is_inner = ray['ring'] == 'inner'
            ray_gain = 0.74 if is_inner else 1.0

            twinkle = 1.0
            if u > 0.54:
                twinkle = 0.65 + 0.35 * math.sin(t_sec * 14.0 + ray['phase'])
            ray_env = env * ray_gain * twinkle
            if ray_env <= 0.015:
                continue

            r_head = radius * spd * ease_now
            r_tail = r_head * tail_frac
            pts = []
            for s in range(seg_count + 1):
                frac = s / seg_count
                r_cur = r_tail + (r_head - r_tail) * frac
                # Approximate travel time along this ray for realistic gravity arch
                u_cur = u * (tail_frac + (1.0 - tail_frac) * frac)
                px = cx + cos_a * r_cur
                py = cy + sin_a * r_cur + grav * (u_cur ** 2.05)
                pts.append((px, py))

            # Draw slender tapered willow filament
            for s in range(seg_count):
                frac = (s + 1) / seg_count
                seg_alpha = int(round(255 * ray_env * (frac ** 1.65) * 0.90))
                if seg_alpha < 3:
                    continue
                seg_col = _lerp_rgb(tip_col, mid_col, frac)
                seg_w = 1 if (frac < 0.45 or is_inner) else 2
                draw.line((pts[s], pts[s + 1]), fill=(*seg_col, seg_alpha), width=seg_w)
                if s >= seg_count - 2 and not is_inner:
                    ga_seg = int(round(255 * ray_env * frac * 0.34))
                    if ga_seg >= 3:
                        gdraw.line(
                            ((pts[s][0] * 0.5, pts[s][1] * 0.5), (pts[s + 1][0] * 0.5, pts[s + 1][1] * 0.5)),
                            fill=(*glow_col, ga_seg),
                            width=2,
                        )

            # Delicate luminous spark head
            hx, hy = pts[-1]
            head_a = int(round(255 * min(1.0, ray_env * 1.15)))
            if head_a >= 4:
                hr = 1.6 if is_inner else 2.2
                head_c = _lerp_rgb(core_col, mid_col, 0.25 if u > 0.55 else 0.0)
                draw.ellipse((hx - hr, hy - hr, hx + hr, hy + hr), fill=(*head_c, head_a))
                ga = int(round(255 * ray_env * 0.48))
                if ga >= 3:
                    gr2 = 3.0 if not is_inner else 2.0
                    gdraw.ellipse((hx * 0.5 - gr2, hy * 0.5 - gr2, hx * 0.5 + gr2, hy * 0.5 + gr2), fill=(*glow_col, ga))

    glow_full = glow_layer.filter(ImageFilter.GaussianBlur(4.5)).resize((w, h), Image.Resampling.BILINEAR)
    combined = Image.alpha_composite(glow_full, crisp)
    # Strictly occlude behind the upper silhouette so words & silhouette remain 100% crisp
    combined.putalpha(ImageChops.multiply(combined.getchannel('A'), inv_upper_alpha))
    return combined
