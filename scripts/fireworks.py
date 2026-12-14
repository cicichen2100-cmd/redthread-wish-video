#!/usr/bin/env python3
"""Full-screen editorial A+D New Year fireworks (hand-drawn crayon/zine bursts + foil starbursts & gold leaf)."""
from __future__ import annotations

import math
import random
from typing import Any

from PIL import Image, ImageChops, ImageDraw, ImageFilter


def _clearance_score(open_mask: Image.Image, cx: int, cy: int, radius: int) -> float:
    w, h = open_mask.size
    x0, y0 = max(0, cx - radius), max(0, cy - radius)
    x1, y1 = min(w, cx + radius), min(h, cy + radius)
    if x1 <= x0 or y1 <= y0:
        return 0.0
    crop = open_mask.crop((x0, y0, x1, y1))
    total = max(1, (x1 - x0) * (y1 - y0))
    return sum(crop.histogram()[200:]) / total


def _draw_4star(
    draw: ImageDraw.ImageDraw,
    cx: float,
    cy: float,
    r_outer: float,
    r_inner: float,
    fill: tuple[int, int, int, int],
    rot: float = 0.0,
) -> None:
    pts = []
    for i in range(8):
        ang = rot + i * math.pi / 4.0
        r = r_outer if i % 2 == 0 else r_inner
        pts.append((cx + math.cos(ang) * r, cy + math.sin(ang) * r))
    draw.polygon(pts, fill=fill)


def _scan_zone_pockets(
    open_mask: Image.Image,
    y_min: int,
    y_max: int,
    x_min: int,
    x_max: int,
    big_r: int,
    core_r: int,
    prefer_y: float,
) -> list[tuple[float, int, int]]:
    w, h = open_mask.size
    cands: list[tuple[float, int, int]] = []
    for y in range(y_min, y_max, 30):
        for x in range(x_min, x_max, 34):
            if open_mask.getpixel((x, y)) < 200:
                continue
            c_core = _clearance_score(open_mask, x, y, core_r)
            if c_core < 0.78:
                continue
            c_big = _clearance_score(open_mask, x, y, big_r)
            edge_x = min(x, w - x) / (w * 0.20)
            edge_bonus = min(1.0, edge_x) * 0.22
            y_bias = 1.0 - abs(y - prefer_y) / max(1.0, (y_max - y_min))
            score = c_big * 1.40 + c_core * 0.65 + edge_bonus + y_bias * 0.28
            cands.append((score, x, y))
    cands.sort(key=lambda item: -item[0])
    return cands


def _pick_spaced(
    cands: list[tuple[float, int, int]],
    count: int,
    min_dist: float,
    min_dy: float,
    canvas_w: int,
    avoid_pts: list[tuple[int, int]] | None = None,
) -> list[tuple[int, int]]:
    chosen: list[tuple[int, int]] = []
    existing = list(avoid_pts or [])
    for idx in range(count):
        pool = [
            c for c in cands
            if all(math.hypot(c[1] - px, c[2] - py) >= min_dist for px, py in chosen + existing)
        ]
        if not pool:
            pool = [
                c for c in cands
                if all(math.hypot(c[1] - px, c[2] - py) >= min_dist * 0.72 for px, py in chosen + existing)
            ]
        if not pool:
            break
        if idx == 1 and chosen:
            first_side = 'left' if chosen[0][0] < canvas_w * 0.5 else 'right'
            opp = [c for c in pool if ('left' if c[1] < canvas_w * 0.5 else 'right') != first_side]
            if opp:
                pool = opp
        staggered = [c for c in pool if all(abs(c[2] - py) >= min_dy for _, py in chosen)]
        pick = staggered[0] if staggered else pool[0]
        chosen.append((pick[1], pick[2]))
    return chosen


def _local_luma(photo: Image.Image | None, cx: int, cy: int, radius: int = 70) -> float:
    if photo is None:
        return 150.0
    w, h = photo.size
    x0, y0 = max(0, cx - radius), max(0, cy - radius)
    x1, y1 = min(w, cx + radius), min(h, cy + radius)
    if x1 <= x0 or y1 <= y0:
        return 150.0
    gray = photo.crop((x0, y0, x1, y1)).convert('L')
    hist = gray.histogram()
    total = max(1, sum(hist))
    return sum(i * c for i, c in enumerate(hist)) / total


def plan_fullscreen_fireworks(
    upper_alpha: Image.Image,
    lower_alpha: Image.Image,
    lower_pos: tuple[int, int],
    connector_alpha: Image.Image | None = None,
    upper_photo: Image.Image | None = None,
    extra_avoid_lower: Image.Image | None = None,
    seed: int = 29,
    duration: float = 19.5,
    style: str = 'handdrawn-foil',
) -> dict[str, Any]:
    """Plan balanced full-screen (upper sky + lower paper) A+D fireworks avoiding subjects and red loop."""
    cw, ph = upper_alpha.size
    ch = ph * 2

    # Build full-canvas subject occlusion mask (upper silhouette + lower cutout)
    subj_mask = Image.new('L', (cw, ch), 0)
    subj_mask.paste(upper_alpha.point(lambda v: 255 if v >= 32 else 0), (0, 0))
    subj_mask.paste(lower_alpha.point(lambda v: 255 if v >= 32 else 0), lower_pos)
    open_full = ImageChops.invert(subj_mask)

    # For placement scoring in lower panel, also keep generous distance from red dashed loop & letterhead ornaments
    place_avoid = subj_mask.copy()
    if connector_alpha is not None:
        conn_dilated = connector_alpha.point(lambda v: 255 if v >= 24 else 0).filter(ImageFilter.MaxFilter(25))
        place_avoid = ImageChops.lighter(place_avoid, conn_dilated)
    if extra_avoid_lower is not None:
        deco_full = Image.new('L', (cw, ch), 0)
        deco_full.paste(extra_avoid_lower.point(lambda v: 255 if v >= 24 else 0).filter(ImageFilter.MaxFilter(15)), (0, ph))
        place_avoid = ImageChops.lighter(place_avoid, deco_full)
    place_open = ImageChops.invert(place_avoid)

    up_cands = _scan_zone_pockets(place_open, 105, int(ph * 0.62), 115, cw - 115, 130, 48, ph * 0.27)
    lo_cands = _scan_zone_pockets(place_open, ph + 85, ch - 110, 110, cw - 110, 120, 46, ph + ph * 0.45)

    up_burst_pts = _pick_spaced(up_cands, 3, min_dist=230, min_dy=45, canvas_w=cw)
    lo_burst_pts = _pick_spaced(lo_cands, 2, min_dist=250, min_dy=60, canvas_w=cw)
    if not up_burst_pts:
        up_burst_pts = [(int(cw * 0.80), int(ph * 0.26)), (int(cw * 0.14), int(ph * 0.23))]
    if not lo_burst_pts:
        lo_burst_pts = [(int(cw * 0.86), ph + int(ph * 0.22))]

    # Hand-drawn zine bursts (A) staggered across upper sky & lower paper during 16.30s -> 19.45s
    burst_specs = [
        (up_burst_pts[0], 'upper', duration - 3.20, 2.50, 148.0, 16),
        (up_burst_pts[1] if len(up_burst_pts) > 1 else None, 'upper', duration - 2.65, 2.35, 108.0, 14),
        (lo_burst_pts[0], 'lower', duration - 2.35, 2.25, 124.0, 14),
        (lo_burst_pts[1] if len(lo_burst_pts) > 1 else None, 'lower', duration - 2.00, 1.95, 98.0, 12),
        (up_burst_pts[2] if len(up_burst_pts) > 2 else None, 'upper', duration - 1.75, 1.70, 86.0, 12),
    ]
    bursts: list[dict[str, Any]] = []
    for idx, (pt, zone, t_start, dur, radius, n_rays) in enumerate(burst_specs):
        if pt is None:
            continue
        rng_b = random.Random(f'fw-a:{seed}:{idx}')
        rays = []
        for i in range(n_rays):
            ang = (2.0 * math.pi * i / n_rays) + rng_b.uniform(-0.11, 0.11)
            spd = rng_b.uniform(0.76, 1.14)
            kind = rng_b.choice(['dash', 'dots', 'star'])
            rays.append({'angle': ang, 'speed': spd, 'kind': kind})
        bursts.append({
            'id': len(bursts) + 1,
            'center': [pt[0], pt[1]],
            'zone': zone,
            'bg_luma': round(_local_luma(upper_photo, pt[0], pt[1]) if zone == 'upper' else 225.0, 1),
            't_start': round(max(15.5, t_start), 3),
            't_end': round(min(duration, t_start + dur), 3),
            'dur': dur,
            'radius': radius,
            'rays': rays,
        })

    # Foil-stamped editorial starbursts (D) placed cleanly near open sky & lower paper corners
    up_star_cands = _scan_zone_pockets(open_full, 85, int(ph * 0.65), 80, cw - 80, 68, 28, ph * 0.30)
    lo_star_cands = _scan_zone_pockets(place_open, ph + 75, ch - 85, 85, cw - 85, 68, 28, ph + ph * 0.45)
    up_star_pts = _pick_spaced(up_star_cands, 5, min_dist=135, min_dy=24, canvas_w=cw)
    lo_star_pts = _pick_spaced(lo_star_cands, 4, min_dist=150, min_dy=30, canvas_w=cw)

    stars: list[dict[str, Any]] = []
    star_timings = [
        (duration - 3.05, 2.45, 48.0),
        (duration - 2.75, 2.35, 38.0),
        (duration - 2.45, 2.25, 30.0),
        (duration - 2.10, 2.00, 32.0),
        (duration - 1.85, 1.80, 24.0),
    ]
    for i, pt in enumerate(up_star_pts):
        ts, dr, rm = star_timings[i % len(star_timings)]
        stars.append({
            'center': [pt[0], pt[1]], 'zone': 'upper',
            't_start': round(max(15.6, ts), 3), 't_end': round(min(duration, ts + dr), 3),
            'dur': dr, 'radius': rm,
        })
    lo_timings = [
        (duration - 2.45, 2.30, 44.0),
        (duration - 2.15, 2.05, 36.0),
        (duration - 1.90, 1.85, 26.0),
        (duration - 1.70, 1.65, 22.0),
    ]
    for i, pt in enumerate(lo_star_pts):
        ts, dr, rm = lo_timings[i % len(lo_timings)]
        stars.append({
            'center': [pt[0], pt[1]], 'zone': 'lower',
            't_start': round(max(15.8, ts), 3), 't_end': round(min(duration, ts + dr), 3),
            'dur': dr, 'radius': rm,
        })

    # Gentle floating warm gold-leaf motes & ambient light dust across entire 1200x1600 canvas
    rng_d = random.Random(f'fw-dust:{seed}')
    dust = [
        {
            'x0': rng_d.uniform(35, cw - 35),
            'y0': rng_d.uniform(20, ch - 40),
            'r': rng_d.uniform(2.0, 4.4),
            'vy': rng_d.uniform(14.0, 34.0),
            'phase': rng_d.uniform(0.0, 6.28),
        }
        for _ in range(48)
    ]
    rng_f = random.Random(f'fw-foil:{seed}')
    flecks = [
        {
            'x0': rng_f.uniform(35, cw - 35),
            'y0': rng_f.uniform(-30, ch - 40),
            'vx': rng_f.uniform(-9.0, 9.0),
            'vy': rng_f.uniform(22.0, 44.0),
            'rw': rng_f.uniform(2.4, 4.8),
            'phase': rng_f.uniform(0.0, 6.28),
            'kind': k % 4,
        }
        for k in range(54)
    ]

    return {
        'style': style,
        'seed': seed,
        'duration': duration,
        'dust_start': 9.5,
        'fx_start': round(min([b['t_start'] for b in bursts] + [s['t_start'] for s in stars]), 3),
        'bursts': bursts,
        'stars': stars,
        'dust': dust,
        'flecks': flecks,
    }


def render_fullscreen_atmosphere(
    plan: dict[str, Any],
    t_sec: float,
    canvas_size: tuple[int, int],
    inv_full_mask: Image.Image,
) -> Image.Image | None:
    """Render full-screen warm dust (t>=9.5s) and editorial A+D fireworks (finale), occluded behind subjects."""
    dust_start = plan['dust_start']
    if t_sec < dust_start:
        return None

    cw, ch = canvas_size
    split_y = ch // 2
    duration = plan['duration']
    style = plan.get('style', 'handdrawn-foil')
    fx = Image.new('RGBA', (cw, ch), (0, 0, 0, 0))
    draw = ImageDraw.Draw(fx)
    drew_anything = False

    # 1. Restrained ambient warm gold dust floating softly across full canvas (9.5s -> 19.5s)
    dust_env = min(1.0, (t_sec - dust_start) / 2.5) * max(0.0, min(1.0, (duration - t_sec) / 0.55))
    if dust_env > 0.02:
        drew_anything = True
        dt = t_sec - dust_start
        for m in plan['dust']:
            x = m['x0'] + 9.0 * math.sin(t_sec * 1.6 + m['phase'])
            y = (m['y0'] - dt * m['vy']) % (ch - 20)
            al = int(round(120 * dust_env * (0.42 + 0.58 * math.sin(t_sec * 3.1 + m['phase']))))
            if al < 6:
                continue
            r = m['r']
            col = (255, 240, 196) if y < split_y else (212, 152, 66)
            draw.ellipse((x - r, y - r, x + r, y + r), fill=(*col, al))

    # 2. Full-screen A+D New Year Finale (16.25s -> 19.45s)
    fx_start = plan['fx_start']
    if t_sec >= fx_start and style != 'none':
        boil = int(t_sec * 8.0)
        glow_layer = Image.new('RGBA', (cw // 2, ch // 2), (0, 0, 0, 0))
        gdraw = ImageDraw.Draw(glow_layer)
        has_glow = False

        # Part A: Hand-drawn Crayon / Zine Fireworks (crimson + antique gold, 8fps organic boil)
        if style in ('handdrawn-foil', 'handdrawn'):
            for bi, b in enumerate(plan['bursts']):
                if not (b['t_start'] <= t_sec < b['t_end']):
                    continue
                u = (t_sec - b['t_start']) / max(0.001, b['dur'])
                fade_in = min(1.0, u / 0.14)
                fade_out = 1.0 if u < 0.52 else max(0.0, ((1.0 - u) / 0.48) ** 1.45)
                zone = b['zone']
                env = fade_in * fade_out * (0.88 if zone == 'upper' else 0.76)
                if env <= 0.02:
                    continue
                drew_anything = True
                ease = 1.0 - (1.0 - u) ** 2.35
                cx, cy = b['center']
                rmax = b['radius']
                rng_j = random.Random(f"a-boil:{plan['seed']}:{bi}:{boil}")
                bg_luma = b.get('bg_luma', 160.0)
                if zone == 'upper' and bg_luma < 110.0:
                    col1 = (244, 120, 96) if bi % 2 == 0 else (252, 218, 134)
                    col2 = (255, 228, 154) if bi % 2 == 0 else (244, 120, 96)
                elif zone == 'upper' and bg_luma < 155.0:
                    col1 = (214, 68, 54) if bi % 2 == 0 else (248, 206, 118)
                    col2 = (250, 214, 126) if bi % 2 == 0 else (214, 68, 54)
                else:
                    col1 = (158, 44, 36) if bi % 2 == 0 else (210, 144, 56)
                    col2 = (218, 158, 66) if bi % 2 == 0 else (158, 44, 36)
                for i, ray in enumerate(b['rays']):
                    ang = ray['angle'] + rng_j.uniform(-0.02, 0.02)
                    spd = ray['speed']
                    col = col1 if i % 2 == 0 else col2
                    r_hi = rmax * spd * ease
                    r_lo = r_hi * (0.28 + 0.34 * u)
                    droop = 22.0 * (u ** 1.85)
                    pts = []
                    for k in range(5):
                        f = k / 4.0
                        rc = r_lo + (r_hi - r_lo) * f
                        wob = rng_j.uniform(-1.5, 1.5)
                        pts.append((
                            cx + math.cos(ang) * rc - math.sin(ang) * wob,
                            cy + math.sin(ang) * rc + math.cos(ang) * wob + droop * (f ** 1.6),
                        ))
                    a = int(round(255 * env))
                    kind = ray['kind']
                    if kind == 'dash':
                        draw.line(pts[:3], fill=(*col, int(a * 0.64)), width=2)
                        draw.line(pts[3:], fill=(*col, a), width=3)
                        ex, ey = pts[-1]
                        draw.ellipse((ex - 2.8, ey - 2.8, ex + 2.8, ey + 2.8), fill=(*col, a))
                    elif kind == 'dots':
                        draw.line(pts[:4], fill=(*col, int(a * 0.56)), width=2)
                        for p in pts[2:]:
                            draw.ellipse((p[0] - 2.3, p[1] - 2.3, p[0] + 2.3, p[1] + 2.3), fill=(*col, a))
                    else:
                        draw.line(pts[:4], fill=(*col, int(a * 0.58)), width=2)
                        ex, ey = pts[-1]
                        sr = 7.0 * (0.55 + 0.45 * ease)
                        if zone == 'upper':
                            _draw_4star(draw, ex, ey, sr * 1.1, sr * 0.30, fill=(255, 246, 222, int(a * 0.92)))
                        _draw_4star(draw, ex, ey, sr * 0.78, sr * 0.22, fill=(*col, a))
                if u < 0.65:
                    ca = int(round(255 * env * (1.0 - u / 0.65)))
                    _draw_4star(draw, cx, cy, 12.0, 3.2, fill=(*col1, ca))

        # Part D: Foil-Stamped Editorial Starbursts (✦) + Full-Screen Drifting Gold Leaf
        if style in ('handdrawn-foil', 'foil'):
            for si, st in enumerate(plan['stars']):
                if not (st['t_start'] <= t_sec < st['t_end']):
                    continue
                u = (t_sec - st['t_start']) / max(0.001, st['dur'])
                pulse = math.sin(math.pi * min(1.0, u / 0.35)) if u < 0.35 else max(0.0, ((1.0 - u) / 0.65) ** 1.35)
                tw = 0.84 + 0.16 * math.sin(t_sec * 8.5 + si * 1.7)
                env = pulse * tw
                if env <= 0.02:
                    continue
                drew_anything = True
                has_glow = True
                sx, sy = st['center']
                zone = st['zone']
                r = st['radius'] * (0.45 + 0.55 * (1.0 - (1.0 - min(1.0, u * 1.6)) ** 2.2))
                a = int(round(255 * min(1.0, env * (0.88 if zone == 'upper' else 0.78))))
                if zone == 'upper':
                    c_hi, c_gold = (255, 246, 218), (228, 170, 84)
                else:
                    c_hi, c_gold = ((255, 244, 216), (206, 142, 58)) if si % 2 == 0 else ((252, 232, 218), (170, 56, 44))
                gr = r * 0.40
                gdraw.ellipse((sx * 0.5 - gr, sy * 0.5 - gr, sx * 0.5 + gr, sy * 0.5 + gr),
                              fill=(*c_gold, int(a * (0.48 if zone == 'upper' else 0.24))))
                if u > 0.10:
                    rr = r * 0.80
                    draw.ellipse((sx - rr, sy - rr, sx + rr, sy + rr),
                                 outline=(*c_gold, int(255 * env * 0.30 * (1.0 - u))), width=1)
                _draw_4star(draw, sx, sy, r * 0.54, r * 0.09, fill=(*c_gold, int(a * 0.68)), rot=math.pi / 4.0)
                _draw_4star(draw, sx, sy, r, r * 0.13, fill=(*c_gold, a), rot=0.0)
                _draw_4star(draw, sx, sy, r * 0.64, r * 0.08, fill=(*c_hi, a), rot=0.0)

            # Drifting gold-leaf flecks crossing BOTH upper sky & lower paper during finale
            dt_fx = t_sec - fx_start
            fleck_env = min(1.0, dt_fx / 0.45) * max(0.0, min(1.0, (duration - t_sec) / 0.50))
            if fleck_env > 0.02:
                drew_anything = True
                for fl in plan['flecks']:
                    x = fl['x0'] + fl['vx'] * dt_fx + 7.0 * math.sin(t_sec * 2.1 + fl['phase'])
                    y = (fl['y0'] + dt_fx * fl['vy']) % (ch + 10)
                    flut = abs(math.cos(t_sec * 4.8 + fl['phase']))
                    fa = int(round(220 * fleck_env * (0.36 + 0.54 * flut)))
                    if fa < 8:
                        continue
                    rw = fl['rw']
                    rh = max(1.2, rw * (0.35 + 0.65 * flut))
                    if y < split_y:
                        col = (246, 204, 118) if fl['kind'] else (255, 248, 224)
                    else:
                        col = (208, 146, 58) if fl['kind'] else (172, 60, 46)
                    draw.ellipse((x - rw, y - rh, x + rw, y + rh), fill=(*col, fa))

        if has_glow:
            glow_up = glow_layer.filter(ImageFilter.GaussianBlur(4.5)).resize((cw, ch), Image.Resampling.BILINEAR)
            fx = Image.alpha_composite(glow_up, fx)

    if not drew_anything:
        return None
    # Strictly occlude behind BOTH upper silhouette and lower cutout so words & face remain 100% pure!
    fx.putalpha(ImageChops.multiply(fx.getchannel('A'), inv_full_mask))
    return fx
