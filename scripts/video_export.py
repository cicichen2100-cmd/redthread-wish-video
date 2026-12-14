#!/usr/bin/env python3
"""Fast deterministic MP4 + BGM export using Pillow state compositing and ffmpeg pipe."""
from __future__ import annotations

import json
import math
from pathlib import Path
import shutil
import subprocess
from typing import Any

from PIL import Image, ImageChops

import fireworks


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
    """Create a 3-panel Start / Mid / End horizontal review sheet for quick visual inspection."""
    tw, th = 400, 533
    gap = 12
    sheet = Image.new('RGB', (tw * 3 + gap * 2, th), (24, 24, 24))
    for i, im in enumerate((start_im, mid_im, end_im)):
        thumb = im.resize((tw, th), Image.Resampling.LANCZOS)
        sheet.paste(thumb, (i * (tw + gap), 0))
    sheet.save(out_path, format='JPEG', quality=94)


def export_video(
    base_canvas_rgba: Image.Image,
    events: list[dict[str, Any]],
    bgm_path: Path,
    output_mp4: Path,
    work_dir: Path,
    fps: int = 24,
    duration: float = 19.5,
    video_size: tuple[int, int] | None = None,
    firework_bursts: list[dict[str, Any]] | None = None,
    upper_alpha: Image.Image | None = None,
) -> dict[str, Any]:
    """Stream run-length encoded word-pop frames (plus restrained finale fireworks) to ffmpeg."""
    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        raise RuntimeError('FFMPEG_MISSING: ffmpeg is required to render the final MP4 video.')
    if not bgm_path.is_file():
        raise FileNotFoundError(f'Missing bundled BGM audio asset: {bgm_path}')

    total_frames = max(1, round(duration * fps))
    canvas_size = base_canvas_rgba.size
    out_size = video_size or canvas_size
    if out_size[0] % 2 or out_size[1] % 2:
        raise ValueError(f'Video dimensions must be even, got {out_size}.')

    # Group events by exact frame index
    by_frame: dict[int, list[dict[str, Any]]] = {}
    for ev in events:
        f = max(1, min(total_frames - 1, int(ev['frame'])))
        by_frame.setdefault(f, []).append(ev)

    bursts = firework_bursts or []
    inv_upper_alpha = (
        ImageChops.invert(upper_alpha.convert('L'))
        if (bursts and upper_alpha is not None)
        else None
    )
    panel_size = upper_alpha.size if upper_alpha is not None else (canvas_size[0], canvas_size[1] // 2)
    fw_start_frame = (
        max(0, min(total_frames, math.floor(min(b['t_start'] for b in bursts) * fps)))
        if (bursts and inv_upper_alpha is not None)
        else total_frames
    )

    # Build fast run-length static states up to fw_start_frame, then per-frame steps during finale fireworks
    static_changes = sorted(f for f in by_frame.keys() if f < fw_start_frame)
    states: list[tuple[int, int, list[dict[str, Any]], bool]] = []
    boundaries = [0] + static_changes + [fw_start_frame]
    for i in range(len(boundaries) - 1):
        f_start = boundaries[i]
        f_end = boundaries[i + 1]
        if f_end <= f_start:
            continue
        states.append((f_start, f_end - f_start, by_frame.get(f_start, []), False))
    for f in range(fw_start_frame, total_frames):
        states.append((f, 1, by_frame.get(f, []), True))

    # Choose encoder (libx264 preferred for universal iOS/Android/web compatibility)
    output_mp4.parent.mkdir(parents=True, exist_ok=True)
    tmp_mp4 = work_dir / 'final-encoding.mp4'
    tmp_mp4.unlink(missing_ok=True)

    mid_target = total_frames // 2
    last_word_frame = max(by_frame.keys()) if by_frame else 0
    # Finale snapshot: right after the last word pops in while subtle fireworks are gently blooming
    finale_target = (
        min(total_frames - 1, max(last_word_frame, round((min(b['t_start'] for b in bursts) + 1.45) * fps)))
        if bursts
        else total_frames - 1
    )
    mid_im: Image.Image | None = None
    start_im: Image.Image | None = None
    end_im: Image.Image | None = None

    def run_encode(vcodec_args: list[str], acodec_args: list[str]) -> tuple[int, str]:
        nonlocal start_im, mid_im, end_im
        cmd = [
            ffmpeg, '-y', '-loglevel', 'error',
            '-f', 'rawvideo', '-vcodec', 'rawvideo',
            '-pix_fmt', 'rgb24',
            '-s', f'{out_size[0]}x{out_size[1]}',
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
        working = base_canvas_rgba.copy()
        written_frames = 0
        try:
            for f_start, repeat, evs, has_fx in states:
                for ev in evs:
                    working.alpha_composite(ev['patch'], tuple(ev['position']))
                frame_rgba = working
                if has_fx and inv_upper_alpha is not None:
                    overlay = fireworks.render_fireworks_overlay(
                        bursts, f_start / fps, panel_size, inv_upper_alpha,
                    )
                    if overlay is not None:
                        frame_rgba = working.copy()
                        frame_rgba.alpha_composite(overlay, (0, 0))
                rgb_full = frame_rgba.convert('RGB')
                if start_im is None:
                    start_im = rgb_full.copy()
                if mid_im is None and f_start + repeat > mid_target:
                    mid_im = rgb_full.copy()
                if end_im is None and f_start + repeat > finale_target:
                    end_im = rgb_full.copy()
                rgb_out = rgb_full if out_size == canvas_size else rgb_full.resize(out_size, Image.Resampling.LANCZOS)
                raw = rgb_out.tobytes()
                for _ in range(repeat):
                    proc.stdin.write(raw)
                    written_frames += 1
            if end_im is None:
                end_im = working.convert('RGB')
        except BrokenPipeError:
            pass
        finally:
            try:
                proc.stdin.close()
            except OSError:
                pass
        stderr_bytes = proc.stderr.read()
        proc.stderr.close()
        rc = proc.wait(timeout=180)
        return rc, stderr_bytes.decode('utf-8', errors='replace').strip()

    # Try H.264 (libx264) + copy exact AAC stream first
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
    assert start_im is not None and end_im is not None
    if mid_im is None:
        mid_im = end_im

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
        'unique_states': len(states),
        'bgm_used': str(bgm_path),
        'review_frames': {
            'start': str(start_path),
            'mid': str(mid_path),
            'end': str(end_path),
            'sheet': str(sheet_path),
        },
    })
    return meta
