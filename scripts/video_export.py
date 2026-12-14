#!/usr/bin/env python3
"""Deterministic editorial MP4 + BGM export with 5 restrained motion layers & full-screen A+D fireworks."""
from __future__ import annotations

import json
import math
from pathlib import Path
import random
import shutil
import subprocess
from typing import Any

from PIL import Image, ImageChops, ImageDraw

import fireworks
import letterhead
import render_connector as connector


def find_ffmpeg() -> str | None:
    exe = shutil.which('ffmpeg')
    if exe:
        return exe
    try:
        import imageio_ffmpeg  # type: ignore
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return None


def find_ffprobe() -> str | None:
    return shutil.which('ffprobe')


def probe_video(path: Path) -> dict[str, Any]:
    ffprobe = find_ffprobe()
    if not ffprobe:
        return {'size_bytes': path.stat().st_size}
    try:
        res = subprocess.run(
            [ffprobe, '-v', 'quiet', '-print_format', 'json', '-show_format', '-show_streams', str(path)],
            capture_output=True, text=True, timeout=30, check=False,
        )
        if res.returncode != 0 or not res.stdout.strip():
            return {'size_bytes': path.stat().st_size}
        data = json.loads(res.stdout)
        v_streams = [s for s in data.get('streams', []) if s.get('codec_type') == 'video']
        a_streams = [s for s in data.get('streams', []) if s.get('codec_type') == 'audio']
        fmt = data.get('format', {})
        info: dict[str, Any] = {
            'size_bytes': path.stat().st_size,
            'duration': round(float(fmt.get('duration', 0.0)), 3),
            'has_video': bool(v_streams),
            'has_audio': bool(a_streams),
        }
        if v_streams:
            vs = v_streams[0]
            info.update({
                'width': int(vs.get('width', 0)),
                'height': int(vs.get('height', 0)),
                'video_codec': vs.get('codec_name'),
                'pix_fmt': vs.get('pix_fmt'),
                'fps': vs.get('r_frame_rate'),
            })
        if a_streams:
            aus = a_streams[0]
            info.update({
                'audio_codec': aus.get('codec_name'),
                'sample_rate': int(aus.get('sample_rate', 0)),
                'channels': int(aus.get('channels', 0)),
            })
        return info
    except Exception:
        return {'size_bytes': path.stat().st_size}


def _make_review_sheet(start_im: Image.Image, mid_im: Image.Image, end_im: Image.Image, out_path: Path) -> None:
    """Create a 3-panel Start / Mid / Finale horizontal review sheet for quick visual QA."""
    tw, th = 400, 533
    gap = 12
    sheet = Image.new('RGB', (tw * 3 + gap * 2, th), (24, 24, 24))
    for i, im in enumerate((start_im, mid_im, end_im)):
        thumb = im.resize((tw, th), Image.Resampling.LANCZOS)
        sheet.paste(thumb, (i * (tw + gap), 0))
    sheet.save(out_path, format='JPEG', quality=94)


def _place_pop_patch(
    canvas: Image.Image,
    patch: Image.Image,
    pos: tuple[int, int],
    scale: float,
    opacity: float,
    dy: float = 0.0,
    clip_mask: Image.Image | None = None,
) -> None:
    if opacity <= 0.01:
        return
    cw, ch = canvas.size
    w, h = patch.size
    nw, nh = max(1, round(w * scale)), max(1, round(h * scale))
    p = patch.resize((nw, nh), Image.Resampling.BICUBIC) if (nw, nh) != (w, h) else patch.copy()
    if opacity < 0.999:
        p.putalpha(p.getchannel('A').point(lambda v: round(v * opacity)))
    px = round(pos[0] + (w - nw) / 2.0)
    py = round(pos[1] + (h - nh) / 2.0 + dy)
    # Clamp strictly inside panel bounds so Pillow alpha_composite never raises on edge-touching words
    dx0, dy0 = max(0, px), max(0, py)
    dx1, dy1 = min(cw, px + nw), min(ch, py + nh)
    if dx1 <= dx0 or dy1 <= dy0:
        return
    sx0, sy0 = dx0 - px, dy0 - py
    sx1, sy1 = sx0 + (dx1 - dx0), sy0 + (dy1 - dy0)
    p = p.crop((sx0, sy0, sx1, sy1))
    if clip_mask is not None:
        p.putalpha(ImageChops.multiply(p.getchannel('A'), clip_mask.crop((dx0, dy0, dx1, dy1))))
    canvas.alpha_composite(p, (dx0, dy0))


def _render_partial_dashed(
    points: list[tuple[float, float]],
    lengths: list[float],
    total_len: float,
    progress: float,
    canvas_size: tuple[int, int],
    color: str,
    full_connector_rgba: Image.Image,
    stroke_width: float = 3.5,
    dash_length: float = 14.0,
    gap_length: float = 3.4,
    y_min_clip: int = 800,
) -> Image.Image:
    progress = max(0.0, min(1.0, progress))
    if progress <= 0.01:
        return Image.new('RGBA', canvas_size, (0, 0, 0, 0))
    if progress >= 0.999:
        return full_connector_rgba
    target = progress * total_len
    sub = [points[0]]
    for i in range(1, len(points)):
        if lengths[i] <= target:
            sub.append(points[i])
        else:
            seg = lengths[i] - lengths[i - 1]
            f = 0.0 if seg <= 1e-9 else (target - lengths[i - 1]) / seg
            sub.append((
                points[i - 1][0] + (points[i][0] - points[i - 1][0]) * f,
                points[i - 1][1] + (points[i][1] - points[i - 1][1]) * f,
            ))
            break
    alpha = connector.render_dashed_mask(
        sub, canvas_size, stroke_width=stroke_width, dash_length=dash_length,
        gap_length=gap_length, supersample=3, y_min_clip=y_min_clip,
    )
    out = Image.new('RGBA', canvas_size, color)
    out.putalpha(alpha)
    return out


def _build_grain_tiles(size: tuple[int, int], seed: int, count: int = 6) -> list[Image.Image]:
    """Precompute 6 light analog film grain tiles looped at 12fps for fast subtle texture."""
    gw, gh = max(120, size[0] // 3), max(160, size[1] // 3)
    tiles = []
    for i in range(count):
        rng = random.Random(f'redthread-grain:{seed}:{i}')
        n = Image.frombytes('L', (gw, gh), bytes(rng.randint(0, 255) for _ in range(gw * gh)))
        n = n.resize(size, Image.Resampling.BILINEAR)
        tiles.append(Image.merge('RGB', (n, n, n)))
    return tiles


def export_video(
    *,
    upper_base_rgba: Image.Image,
    paper_rgba: Image.Image,
    lower_layer: Image.Image,
    lower_pos: tuple[int, int],
    connector_rgba: Image.Image,
    connector_points: list[tuple[float, float]],
    connector_color: str,
    connector_meta: dict[str, Any],
    upper_alpha: Image.Image,
    events: list[dict[str, Any]],
    bgm_path: Path,
    output_mp4: Path,
    work_dir: Path,
    fps: int = 24,
    duration: float = 19.5,
    video_size: tuple[int, int] = (1080, 1440),
    push_in: float = .022,
    firework_plan: dict[str, Any] | None = None,
    lanterns: list[dict[str, Any]] | None = None,
    gold_seam: bool = False,
    seed: int = 29,
) -> dict[str, Any]:
    """Render 19.5s 24fps MP4 with opening stitch-in, letterpress pops, unified breathing, shimmer & full-screen A+D fireworks."""
    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        raise RuntimeError('FFMPEG_MISSING: ffmpeg is required to render the final MP4 video.')
    if not bgm_path.is_file():
        raise FileNotFoundError(f'Missing bundled BGM audio asset: {bgm_path}')

    total_frames = max(1, round(duration * fps))
    cw, ph = upper_base_rgba.size
    canvas_size = (cw, ph * 2)
    out_w, out_h = video_size
    if out_w % 2 or out_h % 2:
        raise ValueError(f'Video dimensions must be even, got {video_size}.')

    # Full-canvas subject occlusion mask (upper silhouette + lower person cutout) for full-screen fireworks
    subj_full = Image.new('L', canvas_size, 0)
    subj_full.paste(upper_alpha.convert('L'), (0, 0))
    subj_full.paste(lower_layer.getchannel('A'), lower_pos)
    inv_full_mask = ImageChops.invert(subj_full)
    inv_lower_mask = inv_full_mask.crop((0, ph, cw, ph * 2))

    # Pre-compose settled lower panel (paper + red dashed loop + lower cutout, 100% opaque from Frame 0!)
    lower_settled = Image.new('RGBA', (cw, ph))
    lower_settled.paste(paper_rgba, (0, 0))
    lower_settled.alpha_composite(connector_rgba.crop((0, ph, cw, ph * 2)), (0, 0))
    lower_settled.alpha_composite(lower_layer, (lower_pos[0], lower_pos[1] - ph))

    # Precompute connector polyline lengths for opening 0.04s -> 1.24s stitch-in animation
    conn_lengths, conn_total = connector.cumulative_lengths(connector_points)
    stitch_end_frame = min(total_frames - 1, max(12, round(1.26 * fps)))
    y_min_clip = int(min(ph, connector_points[0][1]))

    # Precompute reusable subtle film grain tiles at output video resolution
    grain_tiles = _build_grain_tiles((out_w, out_h), seed=seed, count=6)

    # Key QA snapshot targets: Frame 0 (clean opaque cover!), Mid (~9.5s), Finale (all 91 words + full-screen fireworks!)
    last_word_frame = max((int(ev['frame']) for ev in events), default=0)
    mid_target = total_frames // 2
    finale_target = (
        min(total_frames - 2, max(last_word_frame + 8, round((firework_plan['fx_start'] + 1.75) * fps)))
        if firework_plan
        else total_frames - 1
    )

    output_mp4.parent.mkdir(parents=True, exist_ok=True)
    tmp_mp4 = work_dir / 'final-encoding.mp4'
    tmp_mp4.unlink(missing_ok=True)

    # Letterpress 4-frame pop-settle curve
    pop_scales = (0.86, 1.04, 1.01, 1.00)
    pop_opas = (0.42, 0.90, 0.98, 1.00)
    pop_dys = (4.0, -1.0, 0.0, 0.0)
    ev_list = [(int(ev['frame']), ev) for ev in events]

    start_im: Image.Image | None = None
    mid_im: Image.Image | None = None
    end_im: Image.Image | None = None

    def run_encode(vcodec_args: list[str], acodec_args: list[str]) -> tuple[int, str]:
        nonlocal start_im, mid_im, end_im
        cmd = [
            ffmpeg, '-y', '-loglevel', 'error',
            '-f', 'rawvideo', '-vcodec', 'rawvideo',
            '-pix_fmt', 'rgb24',
            '-s', f'{out_w}x{out_h}',
            '-r', str(fps),
            '-i', 'pipe:0',
            '-i', str(bgm_path),
            '-map', '0:v:0', '-map', '1:a:0',
            *vcodec_args,
            *acodec_args,
            '-shortest',
            '-movflags', '+faststart',
            str(tmp_mp4),
        ]
        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        assert proc.stdin is not None and proc.stderr is not None

        settled_upper = upper_base_rgba.copy()
        settled_done: set[int] = set()
        shimmer_start = max(16.0, (last_word_frame / fps) - 0.02) if ev_list else duration + 1.0
        shimmer_end = min(duration, shimmer_start + 1.40)

        try:
            for fi in range(total_frames):
                t = fi / fps

                # --- 1. Upper panel: bake finished words & animate active 4-frame letterpress pop-ins ---
                active_pops = []
                for idx_e, (ef, ev) in enumerate(ev_list):
                    if fi >= ef + 4:
                        if idx_e not in settled_done:
                            settled_upper.alpha_composite(ev['patch'], tuple(ev['position']))
                            settled_done.add(idx_e)
                    elif ef <= fi < ef + 4:
                        active_pops.append((fi - ef, ev))

                up_cur = settled_upper.copy() if (active_pops or (shimmer_start <= t <= shimmer_end)) else settled_upper
                for age, ev in active_pops:
                    _place_pop_patch(up_cur, ev['patch'], tuple(ev['position']),
                                     pop_scales[age], pop_opas[age], pop_dys[age],
                                     clip_mask=upper_alpha)

                # --- 2. Completion warm golden shimmer wave sweeping across silhouette ---
                if shimmer_start <= t <= shimmer_end:
                    u_sw = (t - shimmer_start) / max(0.01, shimmer_end - shimmer_start)
                    sy = int(120 + u_sw * (ph - 80))
                    band = Image.new('RGBA', (cw, ph), (0, 0, 0, 0))
                    bd = ImageDraw.Draw(band)
                    for dy in range(-52, 53, 4):
                        yl = sy + dy
                        if 0 <= yl < ph:
                            k = math.cos((dy / 52.0) * math.pi * 0.5) ** 2
                            bd.rectangle((0, yl, cw, yl + 4),
                                         fill=(255, 226, 152, int(round(56 * k * math.sin(math.pi * u_sw)))))
                    band.putalpha(ImageChops.multiply(band.getchannel('A'), upper_alpha))
                    up_cur.alpha_composite(band, (0, 0))

                # --- 3. Composite full 1200x1600 canvas (100% opaque from Frame 0!) ---
                canvas = Image.new('RGBA', canvas_size)
                canvas.paste(up_cur, (0, 0))

                if fi < stitch_end_frame:
                    # Opening 0.04s -> 1.24s: red dashed thread stitches smoothly into lower person's shoulder
                    lo_cur = paper_rgba.copy()
                    if lanterns:
                        letterhead.composite_swaying_lanterns(lo_cur, lanterns, t)
                    canvas.paste(lo_cur, (0, ph))
                    p_th = max(0.0, min(1.0, (t - 0.04) / 1.20))
                    eased_th = 1.0 - (1.0 - p_th) ** 1.7
                    partial = _render_partial_dashed(
                        connector_points, conn_lengths, conn_total, eased_th,
                        canvas_size, connector_color, connector_rgba,
                        stroke_width=connector_meta.get('stroke_width', 3.5),
                        dash_length=connector_meta.get('dash_length', 14.0),
                        gap_length=connector_meta.get('gap_length', 3.4),
                        y_min_clip=y_min_clip,
                    )
                    canvas.alpha_composite(partial, (0, 0))
                    canvas.alpha_composite(lower_layer, lower_pos)
                else:
                    if lanterns:
                        lo_cur = lower_settled.copy()
                        letterhead.composite_swaying_lanterns(lo_cur, lanterns, t, inv_mask=inv_lower_mask)
                        canvas.paste(lo_cur, (0, ph))
                    else:
                        canvas.paste(lower_settled, (0, ph))

                if gold_seam:
                    ImageDraw.Draw(canvas).line([(0, ph), (cw, ph)], fill=(214, 168, 86, 175), width=2)

                # --- 4. Full-screen warm light dust (9.5s+) & A+D editorial fireworks finale (16.3s+) ---
                if firework_plan is not None:
                    fx_layer = fireworks.render_fullscreen_atmosphere(
                        firework_plan, t, canvas_size, inv_full_mask,
                    )
                    if fx_layer is not None:
                        canvas.alpha_composite(fx_layer, (0, 0))

                rgb_full = canvas.convert('RGB')

                # --- 5. Unified gentle whole-canvas breathing zoom (1.000 -> 1.022, zero seam drift!) ---
                z = 1.0 + push_in * (t / max(0.1, duration))
                if z > 1.0005:
                    zw, zh = round(out_w * z), round(out_h * z)
                    rgb_out = rgb_full.resize((zw, zh), Image.Resampling.BILINEAR)
                    x0, y0 = (zw - out_w) // 2, (zh - out_h) // 2
                    rgb_out = rgb_out.crop((x0, y0, x0 + out_w, y0 + out_h))
                else:
                    rgb_out = rgb_full if (out_w, out_h) == canvas_size else rgb_full.resize((out_w, out_h), Image.Resampling.LANCZOS)

                # Subtle 12fps analog film grain (3.2%)
                gt = grain_tiles[(fi // 2) % len(grain_tiles)]
                rgb_out = Image.blend(rgb_out, ImageChops.soft_light(rgb_out, gt), 0.032)

                if fi == 0:
                    start_im = rgb_full.copy()
                if fi == mid_target:
                    mid_im = rgb_full.copy()
                if fi == finale_target:
                    end_im = rgb_full.copy()

                proc.stdin.write(rgb_out.tobytes())
        except BrokenPipeError:
            pass
        finally:
            try:
                proc.stdin.close()
            except OSError:
                pass
        stderr_bytes = proc.stderr.read()
        proc.stderr.close()
        rc = proc.wait(timeout=240)
        return rc, stderr_bytes.decode('utf-8', errors='replace').strip()

    attempts = [
        (['-c:v', 'libx264', '-preset', 'medium', '-crf', '18', '-pix_fmt', 'yuv420p'], ['-c:a', 'copy']),
        (['-c:v', 'libx264', '-preset', 'medium', '-crf', '18', '-pix_fmt', 'yuv420p'], ['-c:a', 'aac', '-b:a', '128k']),
        (['-c:v', 'libopenh264', '-pix_fmt', 'yuv420p'], ['-c:a', 'copy']),
        (['-c:v', 'mpeg4', '-q:v', '3', '-pix_fmt', 'yuv420p'], ['-c:a', 'copy']),
    ]
    last_err = ''
    succeeded = False
    for v_args, a_args in attempts:
        start_im = mid_im = end_im = None
        rc, err = run_encode(v_args, a_args)
        if rc == 0 and tmp_mp4.is_file() and tmp_mp4.stat().st_size > 1000:
            succeeded = True
            break
        last_err = err
    if not succeeded:
        raise RuntimeError(f'VIDEO_ENCODE_FAILED: ffmpeg could not encode MP4. {last_err}')

    shutil.move(str(tmp_mp4), str(output_mp4))
    assert start_im is not None
    if mid_im is None:
        mid_im = start_im
    if end_im is None:
        end_im = mid_im

    start_path = work_dir / 'frame-start.png'
    mid_path = work_dir / 'frame-mid.png'
    end_path = work_dir / 'frame-end.png'
    sheet_path = work_dir / 'review-sheet.jpg'
    start_im.save(start_path)
    mid_im.save(mid_path)
    end_im.save(end_path)
    _make_review_sheet(start_im, mid_im, end_im, sheet_path)

    meta = probe_video(output_mp4)
    meta.update({
        'target_fps': fps,
        'target_duration': duration,
        'total_frames': total_frames,
        'bgm_used': str(bgm_path),
        'motion_layers': [
            'opening-dashed-thread-stitch-in',
            'letterpress-4frame-word-pop',
            'unified-canvas-camera-breath-and-film-grain',
            'completion-silhouette-shimmer-and-warm-dust',
            *(('letterhead-swaying-lanterns',) if lanterns else ()),
            f"fullscreen-fireworks:{firework_plan['style']}" if firework_plan else 'fullscreen-fireworks:disabled',
        ],
        'review_frames': {
            'start': str(start_path),
            'mid': str(mid_path),
            'end': str(end_path),
            'sheet': str(sheet_path),
        },
    })
    return meta
