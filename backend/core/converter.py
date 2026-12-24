"""Core sticker transcoding engine.

Capabilities:
- 6-tier adaptive FFmpeg GIF compression with Pillow animated WebP decoding
- 4-tier static PNG/JPEG normalization
- 2-frame looping GIF89a wrapper for static images (?as_gif=1)
"""
from __future__ import annotations

import io
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import List, Tuple

from PIL import Image, ImageOps, ImageSequence


class ConversionError(Exception):
    pass


@dataclass
class ConversionResult:
    output_path: Path
    is_animated: bool
    orig_format: str
    output_format: str
    output_size_bytes: int
    tier_used: int


# (max_side_px, fps, max_colors)
ANIMATED_TIERS: List[Tuple[int, int, int]] = [
    (480, 15, 256),
    (360, 12, 128),
    (280, 10, 96),
    (240, 8, 64),
    (200, 8, 48),
    (160, 6, 32),
]

STATIC_MAX_SIDE = 800
DEFAULT_MAX_OUTPUT_BYTES = 1_048_576  # 1 MiB WeChat high-compatibility default


def check_ffmpeg_available(ffmpeg_path: str = "ffmpeg") -> Tuple[bool, str]:
    """Verify whether FFmpeg is executable and return (available, version_or_error)."""
    try:
        proc = subprocess.run(
            [ffmpeg_path, "-version"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=5,
        )
        if proc.returncode == 0:
            first_line = (proc.stdout or "").splitlines()[:1]
            return True, (first_line[0].strip() if first_line else "ffmpeg ok")
        return False, (proc.stderr or f"exit code {proc.returncode}").strip()
    except FileNotFoundError:
        return False, f"未找到 FFmpeg 可执行文件 ({ffmpeg_path})"
    except (subprocess.SubprocessError, OSError) as exc:
        return False, str(exc)


def detect_image_info(raw_bytes: bytes) -> Tuple[str, bool]:
    if not raw_bytes:
        raise ConversionError("Empty image payload")
    try:
        with Image.open(io.BytesIO(raw_bytes)) as img:
            fmt = (img.format or "unknown").lower()
            n_frames = getattr(img, "n_frames", 1)
            is_animated = bool(getattr(img, "is_animated", False)) or n_frames > 1
            return fmt, is_animated
    except Exception as exc:
        raise ConversionError(f"Unsupported or corrupt image data: {exc}") from exc


def _convert_static(
    raw_bytes: bytes,
    orig_format: str,
    output_dir: Path,
    stem: str,
    max_bytes: int,
) -> ConversionResult:
    try:
        with Image.open(io.BytesIO(raw_bytes)) as img:
            img.load()
            img = ImageOps.exif_transpose(img)
            has_alpha = img.mode in ("RGBA", "LA") or (
                img.mode == "P" and "transparency" in img.info
            )
            work = img.convert("RGBA") if has_alpha else img.convert("RGB")
            if max(work.size) > STATIC_MAX_SIDE:
                work.thumbnail((STATIC_MAX_SIDE, STATIC_MAX_SIDE), Image.Resampling.LANCZOS)

            if has_alpha:
                png_buf = io.BytesIO()
                work.save(png_buf, format="PNG", optimize=True)
                png_bytes = png_buf.getvalue()
                if len(png_bytes) <= max_bytes:
                    out_path = output_dir / f"{stem}.png"
                    out_path.write_bytes(png_bytes)
                    return ConversionResult(
                        output_path=out_path,
                        is_animated=False,
                        orig_format=orig_format,
                        output_format="png",
                        output_size_bytes=len(png_bytes),
                        tier_used=1,
                    )

            # Fallback or non-alpha path: JPEG compression tiers
            if work.mode == "RGBA":
                bg = Image.new("RGB", work.size, (255, 255, 255))
                bg.paste(work, mask=work.split()[3])
                rgb = bg
            else:
                rgb = work.convert("RGB")

            for tier_idx, (side_cap, quality) in enumerate(
                [(STATIC_MAX_SIDE, 88), (STATIC_MAX_SIDE, 75), (600, 65), (480, 55)],
                start=1,
            ):
                candidate = rgb.copy()
                if max(candidate.size) > side_cap:
                    candidate.thumbnail((side_cap, side_cap), Image.Resampling.LANCZOS)
                jpg_buf = io.BytesIO()
                candidate.save(jpg_buf, format="JPEG", quality=quality, optimize=True)
                jpg_bytes = jpg_buf.getvalue()
                if len(jpg_bytes) <= max_bytes:
                    out_path = output_dir / f"{stem}.jpg"
                    out_path.write_bytes(jpg_bytes)
                    return ConversionResult(
                        output_path=out_path,
                        is_animated=False,
                        orig_format=orig_format,
                        output_format="jpg",
                        output_size_bytes=len(jpg_bytes),
                        tier_used=tier_idx,
                    )
    except ConversionError:
        raise
    except Exception as exc:
        raise ConversionError(f"Static image conversion failed: {exc}") from exc

    raise ConversionError(f"Static image exceeds max_bytes ({max_bytes}) after compression")


def _extract_webp_frames(raw_bytes: bytes, tmp_dir: Path) -> Path:
    list_path = tmp_dir / "frames.txt"
    lines: List[str] = []
    last_frame_name: str = ""
    try:
        with Image.open(io.BytesIO(raw_bytes)) as img:
            default_duration = img.info.get("duration") or 80
            for idx, frame in enumerate(ImageSequence.Iterator(img)):
                frame_name = f"frame_{idx:04d}.png"
                frame_path = tmp_dir / frame_name
                frame.convert("RGBA").save(frame_path, format="PNG")
                duration_ms = frame.info.get("duration") or default_duration
                duration_sec = max(float(duration_ms) / 1000.0, 0.02)
                lines.append(f"file '{frame_name}'")
                lines.append(f"duration {duration_sec:.4f}")
                last_frame_name = frame_name
    except Exception as exc:
        raise ConversionError(f"Failed to decode animated WebP frames: {exc}") from exc
    if not last_frame_name:
        raise ConversionError("Animated WebP contained no frames")
    # FFmpeg concat demuxer requires repeating the final file entry so its duration is honored
    lines.append(f"file '{last_frame_name}'")
    list_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return list_path


def _run_ffmpeg_tier(
    ffmpeg_path: str,
    input_args: List[str],
    out_path: Path,
    max_side: int,
    fps: int,
    max_colors: int,
) -> None:
    vf = (
        f"fps={fps},"
        f"scale='min({max_side},iw)':'min({max_side},ih)':"
        f"force_original_aspect_ratio=decrease:flags=lanczos,"
        f"split[s0][s1];"
        f"[s0]palettegen=max_colors={max_colors}:stats_mode=diff:reserve_transparent=1[p];"
        f"[s1][p]paletteuse=dither=bayer:bayer_scale=3:alpha_threshold=128"
    )
    cmd = [
        ffmpeg_path,
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        *input_args,
        "-filter_complex",
        vf,
        "-loop",
        "0",
        str(out_path),
    ]
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=60,
        )
    except FileNotFoundError as exc:
        raise ConversionError(
            f"FFmpeg binary not found at '{ffmpeg_path}'. Install FFmpeg or set FFMPEG_PATH."
        ) from exc
    except subprocess.TimeoutExpired as exc:
        raise ConversionError("FFmpeg conversion timed out after 60s") from exc
    except OSError as exc:
        raise ConversionError(f"FFmpeg execution error: {exc}") from exc
    if proc.returncode != 0:
        raise ConversionError(f"FFmpeg failed (code {proc.returncode}): {proc.stderr.strip()}")


def _convert_animated(
    raw_bytes: bytes,
    orig_format: str,
    output_dir: Path,
    stem: str,
    ffmpeg_path: str,
    max_bytes: int,
) -> ConversionResult:
    # Fast pass-through if already a compact GIF within dimensions and byte budget
    if orig_format == "gif" and len(raw_bytes) <= min(max_bytes, 1_500_000):
        try:
            with Image.open(io.BytesIO(raw_bytes)) as im:
                w, h = im.size
            if max(w, h) <= 480:
                final_path = output_dir / f"{stem}.gif"
                final_path.write_bytes(raw_bytes)
                return ConversionResult(
                    output_path=final_path,
                    is_animated=True,
                    orig_format=orig_format,
                    output_format="gif",
                    output_size_bytes=len(raw_bytes),
                    tier_used=1,
                )
        except Exception:
            pass

    with tempfile.TemporaryDirectory(prefix="dy_stk_") as tmp_str:
        tmp_dir = Path(tmp_str)
        if orig_format == "webp":
            list_path = _extract_webp_frames(raw_bytes, tmp_dir)
            input_args = ["-f", "concat", "-safe", "0", "-i", str(list_path)]
        else:
            in_path = tmp_dir / f"input.{orig_format if orig_format.isalnum() else 'gif'}"
            in_path.write_bytes(raw_bytes)
            input_args = ["-i", str(in_path)]

        last_size = 0
        for tier_idx, (max_side, fps, max_colors) in enumerate(ANIMATED_TIERS, start=1):
            candidate = tmp_dir / f"tier_{tier_idx}.gif"
            _run_ffmpeg_tier(ffmpeg_path, input_args, candidate, max_side, fps, max_colors)
            size = candidate.stat().st_size
            last_size = size
            if size <= max_bytes:
                final_path = output_dir / f"{stem}.gif"
                shutil.copy2(candidate, final_path)
                return ConversionResult(
                    output_path=final_path,
                    is_animated=True,
                    orig_format=orig_format,
                    output_format="gif",
                    output_size_bytes=size,
                    tier_used=tier_idx,
                )

    raise ConversionError(
        f"Animated sticker exceeds max_bytes ({max_bytes}) even at Tier {len(ANIMATED_TIERS)} (got {last_size} bytes)"
    )


def convert_sticker(
    raw_bytes: bytes,
    output_dir: Path,
    stem: str,
    ffmpeg_path: str = "ffmpeg",
    max_bytes: int = DEFAULT_MAX_OUTPUT_BYTES,
) -> ConversionResult:
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    orig_format, is_animated = detect_image_info(raw_bytes)
    if is_animated:
        return _convert_animated(raw_bytes, orig_format, output_dir, stem, ffmpeg_path, max_bytes)
    return _convert_static(raw_bytes, orig_format, output_dir, stem, max_bytes)


def _pick_opaque_pixel(rgba: Image.Image) -> Tuple[int, int] | None:
    """Pick an opaque pixel (preferring corners/edges) for an imperceptible Frame-1 delta."""
    w, h = rgba.size
    alpha = rgba.getchannel("A")
    for pt in ((0, 0), (w - 1, 0), (0, h - 1), (w - 1, h - 1)):
        if alpha.getpixel(pt) >= 128:
            return pt
    for x in range(w):
        if alpha.getpixel((x, 0)) >= 128:
            return (x, 0)
        if alpha.getpixel((x, h - 1)) >= 128:
            return (x, h - 1)
    for y in range(h):
        if alpha.getpixel((0, y)) >= 128:
            return (0, y)
        if alpha.getpixel((w - 1, y)) >= 128:
            return (w - 1, y)
    bbox = alpha.point(lambda a: 255 if a >= 128 else 0).getbbox()
    if bbox:
        for y in range(bbox[1], bbox[3]):
            for x in range(bbox[0], bbox[2]):
                if alpha.getpixel((x, y)) >= 128:
                    return (x, y)
    return None


def static_to_gif(path: Path, max_bytes: int = 1024 * 1024) -> bytes:
    """Wrap a static image into a true pixel-distinct 2-frame looping GIF89a (<= 1 MiB).

    WeChat (especially iOS) treats single-frame GIFs and zero-delta duplicate-frame GIFs
    as static images (blocking direct "Add to Sticker"). This encoder writes a standard
    GIF89a with NETSCAPE2.0 (loop=0), two GCE blocks (300ms each, disposal=2), and a
    guaranteed visually imperceptible +/-1 RGB delta on one opaque corner pixel stored in
    a dedicated palette entry (index 254) so neither quantizers nor decoders can fold the
    two frames into one.
    """
    try:
        with Image.open(path) as source:
            source = ImageOps.exif_transpose(source)
            source.thumbnail((480, 480), Image.Resampling.LANCZOS)
            base_rgba = source.convert("RGBA")

        for edge in (480, 360, 280, 220):
            rgba = base_rgba.copy()
            rgba.thumbnail((edge, edge), Image.Resampling.LANCZOS)
            alpha = rgba.getchannel("A")
            trans_mask = alpha.point(lambda a: 255 if a < 128 else 0)
            has_alpha = trans_mask.getbbox() is not None

            pt = _pick_opaque_pixel(rgba)
            if pt is None:
                # Fully transparent edge case: place one opaque corner pixel so 2 frames differ
                rgba.putpixel((0, 0), (128, 128, 128, 255))
                alpha = rgba.getchannel("A")
                trans_mask = alpha.point(lambda a: 255 if a < 128 else 0)
                has_alpha = trans_mask.getbbox() is not None
                pt = (0, 0)

            # Composite onto white before quantizing so semi-transparent borders avoid black halos
            if has_alpha:
                rgb_base = Image.new("RGB", rgba.size, (255, 255, 255))
                rgb_base.paste(rgba, mask=alpha)
            else:
                rgb_base = rgba.convert("RGB")

            # Reserve palette index 254 for the Frame-1 +/-1 RGB pixel and 255 for transparency.
            frame0 = rgb_base.quantize(colors=254, method=Image.Quantize.MEDIANCUT)
            pal = list(frame0.getpalette() or [])
            if len(pal) < 768:
                pal.extend([0] * (768 - len(pal)))

            if has_alpha:
                frame0.paste(255, mask=trans_mask)
                pal[255 * 3 : 255 * 3 + 3] = [0, 0, 0]

            idx0 = int(frame0.getpixel(pt))
            r0, g0, b0 = pal[idx0 * 3], pal[idx0 * 3 + 1], pal[idx0 * 3 + 2]
            r1 = r0 + 1 if r0 < 255 else r0 - 1
            pal[254 * 3 : 254 * 3 + 3] = [r1, g0, b0]
            frame0.putpalette(pal)

            frame1 = frame0.copy()
            frame1.putpixel(pt, 254)
            frame1.putpalette(pal)

            buf = io.BytesIO()
            save_kwargs = {
                "format": "GIF",
                "save_all": True,
                "append_images": [frame1],
                "duration": [300, 300],
                "loop": 0,
                "disposal": 2,
                "optimize": False,
            }
            if has_alpha:
                save_kwargs["transparency"] = 255
            frame0.save(buf, **save_kwargs)
            data = buf.getvalue()
            if len(data) <= max_bytes:
                return data
    except (OSError, ValueError, Image.DecompressionBombError) as exc:
        raise ConversionError(f"Static-to-GIF conversion failed: {exc}") from exc
    raise ConversionError(f"Static GIF exceeds {max_bytes} bytes")
