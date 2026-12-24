from __future__ import annotations

import io
import struct
from pathlib import Path

import pytest
from PIL import Image, ImageChops, ImageDraw

from backend.config import discover_ffmpeg_path
from backend.core.converter import (
    ConversionError,
    check_ffmpeg_available,
    convert_sticker,
    detect_image_info,
    static_to_gif,
)

FFMPEG_BIN = discover_ffmpeg_path("ffmpeg")


def _make_static_png(size=(1200, 900)) -> bytes:
    img = Image.new("RGBA", size, (255, 100, 50, 200))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _make_animated_webp(frames=8, size=(320, 320)) -> bytes:
    imgs = []
    for i in range(frames):
        im = Image.new("RGBA", size, (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        d.ellipse([20 + i * 20, 40, 140 + i * 20, 160], fill=(40 * i % 255, 180, 220, 255))
        imgs.append(im)
    buf = io.BytesIO()
    imgs[0].save(
        buf,
        format="WEBP",
        save_all=True,
        append_images=imgs[1:],
        duration=[80, 120] * (frames // 2),
        loop=0,
    )
    return buf.getvalue()


def _make_heavy_animated_gif(frames=16, size=(480, 480)) -> bytes:
    imgs = []
    for f in range(frames):
        im = Image.new("RGB", size, ((f * 17) % 255, (f * 31) % 255, (f * 47) % 255))
        d = ImageDraw.Draw(im)
        for step in range(0, size[0], 12):
            offset = (step + f * 7) % size[0]
            d.rectangle(
                [offset, (step * 3) % size[1], offset + 10, ((step * 3) % size[1]) + 10],
                fill=((step * 5 + f * 19) % 255, (step * 11 + f * 13) % 255, (step * 7 + f * 29) % 255),
            )
            d.line(
                [(0, (step + f * 11) % size[1]), (size[0], (size[1] - step + f * 5) % size[1])],
                fill=((f * 43 + step) % 255, 220, (255 - step) % 255),
                width=2,
            )
        imgs.append(im)
    buf = io.BytesIO()
    imgs[0].save(buf, format="GIF", save_all=True, append_images=imgs[1:], duration=60, loop=0)
    return buf.getvalue()


def test_static_png_resized_and_kept_under_1mb_default(tmp_path: Path):
    raw = _make_static_png()
    fmt, is_anim = detect_image_info(raw)
    assert fmt == "png" and is_anim is False

    res = convert_sticker(raw, tmp_path, "static1", ffmpeg_path=FFMPEG_BIN)
    assert res.is_animated is False
    assert res.output_size_bytes <= 1_048_576
    with Image.open(res.output_path) as out:
        assert max(out.size) <= 800


def test_animated_webp_converts_via_pillow_and_ffmpeg(tmp_path: Path):
    ok, _ = check_ffmpeg_available(FFMPEG_BIN)
    assert ok, f"FFmpeg must be available for animated conversion tests: {FFMPEG_BIN}"

    raw = _make_animated_webp()
    fmt, is_anim = detect_image_info(raw)
    assert fmt == "webp" and is_anim is True

    res = convert_sticker(raw, tmp_path, "anim_webp", ffmpeg_path=FFMPEG_BIN)
    assert res.is_animated is True
    assert res.output_format == "gif"
    assert res.output_size_bytes <= 1_048_576
    with Image.open(res.output_path) as out:
        assert getattr(out, "is_animated", False) is True


def test_heavy_gif_steps_down_6_tiers(tmp_path: Path):
    raw = _make_heavy_animated_gif()
    tier1 = convert_sticker(raw, tmp_path, "heavy_t1", ffmpeg_path=FFMPEG_BIN, max_bytes=10_000_000)
    assert tier1.tier_used == 1
    budget = max(int(tier1.output_size_bytes * 0.65), 10_000)
    res = convert_sticker(raw, tmp_path, "heavy_gif", ffmpeg_path=FFMPEG_BIN, max_bytes=budget)
    assert res.output_format == "gif"
    assert res.output_size_bytes <= budget
    assert res.tier_used >= 2


def _parse_gif_structure(data: bytes) -> dict:
    assert data[:6] == b"GIF89a"
    pos = 6
    _, _, packed, _, _ = struct.unpack("<HHBBB", data[pos : pos + 7])
    pos += 7
    if packed & 0x80:
        pos += 3 * (2 ** ((packed & 0x07) + 1))
    apps, gces, imgs = [], [], []
    while pos < len(data):
        intro = data[pos]
        pos += 1
        if intro == 0x3B:
            break
        if intro == 0x21:
            label = data[pos]
            pos += 1
            if label == 0xF9:
                bsize = data[pos]
                gpacked, delay_cs, trans_idx = struct.unpack("<BHB", data[pos + 1 : pos + 1 + bsize])
                pos += 1 + bsize + 1
                gces.append({"delay_cs": delay_cs, "disposal": (gpacked >> 2) & 0x07, "has_trans": bool(gpacked & 1), "trans_idx": trans_idx})
            elif label == 0xFF:
                bsize = data[pos]
                app_id = data[pos + 1 : pos + 1 + bsize]
                pos += 1 + bsize
                sub = bytearray()
                while data[pos] != 0:
                    slen = data[pos]
                    sub.extend(data[pos + 1 : pos + 1 + slen])
                    pos += 1 + slen
                pos += 1
                apps.append((app_id, bytes(sub)))
            else:
                while data[pos] != 0:
                    pos += 1 + data[pos]
                pos += 1
        elif intro == 0x2C:
            start = pos - 1
            _, _, _, _, ipacked = struct.unpack("<HHHHB", data[pos : pos + 9])
            pos += 9
            if ipacked & 0x80:
                pos += 3 * (2 ** ((ipacked & 0x07) + 1))
            pos += 1
            while data[pos] != 0:
                pos += 1 + data[pos]
            pos += 1
            imgs.append(data[start:pos])
    return {"apps": apps, "gces": gces, "imgs": imgs}


@pytest.mark.parametrize("ext", ["png", "jpg", "webp"])
def test_static_to_gif_builds_2frame_pixel_distinct_gif89a(tmp_path: Path, ext: str):
    src = tmp_path / f"sample.{ext}"
    im = Image.new("RGB", (960, 640), (220, 40, 40))
    if ext == "png":
        im.putalpha(255)
        im.paste((0, 0, 0, 0), (0, 0, 240, 240))
    im.save(src)

    gif_bytes = static_to_gif(src)
    assert gif_bytes.startswith(b"GIF89a")
    assert len(gif_bytes) <= 1024 * 1024

    parsed = _parse_gif_structure(gif_bytes)
    assert (b"NETSCAPE2.0", b"\x01\x00\x00") in parsed["apps"]
    assert len(parsed["gces"]) == 2
    assert all(g["delay_cs"] > 0 and g["delay_cs"] <= 50 and g["disposal"] == 2 for g in parsed["gces"])
    assert len(parsed["imgs"]) == 2
    assert parsed["imgs"][0] != parsed["imgs"][1]

    with Image.open(io.BytesIO(gif_bytes)) as gif:
        assert gif.size == (480, 320)
        assert gif.is_animated and gif.n_frames == 2 and gif.info["loop"] == 0
        frames = []
        for idx in range(2):
            gif.seek(idx)
            assert gif.info["duration"] == 300
            frame = gif.convert("RGBA")
            assert frame.getpixel((0, 0))[3] == (0 if ext == "png" else 255)
            frames.append(frame)

        rgb_diff = ImageChops.difference(frames[0].convert("RGB"), frames[1].convert("RGB"))
        assert rgb_diff.getbbox() is not None
        raw_diff = rgb_diff.tobytes()
        diff_pixels = [
            (raw_diff[i], raw_diff[i + 1], raw_diff[i + 2])
            for i in range(0, len(raw_diff), 3)
            if raw_diff[i] or raw_diff[i + 1] or raw_diff[i + 2]
        ]
        assert len(diff_pixels) == 1
        assert max(diff_pixels[0]) == 1


@pytest.mark.parametrize("color", [(255, 255, 255), (0, 0, 0)])
def test_static_to_gif_handles_solid_single_color_images(tmp_path: Path, color: tuple[int, int, int]):
    src = tmp_path / f"solid_{color[0]}.png"
    Image.new("RGB", (200, 200), color).save(src)
    gif_bytes = static_to_gif(src)
    parsed = _parse_gif_structure(gif_bytes)
    assert (b"NETSCAPE2.0", b"\x01\x00\x00") in parsed["apps"]
    assert len(parsed["gces"]) == 2
    assert parsed["imgs"][0] != parsed["imgs"][1]
    with Image.open(io.BytesIO(gif_bytes)) as gif:
        assert gif.is_animated and gif.n_frames == 2
        gif.seek(0)
        f0 = gif.convert("RGB")
        gif.seek(1)
        f1 = gif.convert("RGB")
        assert ImageChops.difference(f0, f1).getbbox() is not None


def test_impossible_limit_raises_conversion_error(tmp_path: Path):
    raw = _make_animated_webp()
    with pytest.raises(ConversionError, match="Tier 6"):
        convert_sticker(raw, tmp_path, "too_small", ffmpeg_path=FFMPEG_BIN, max_bytes=100)


def test_corrupt_and_missing_ffmpeg_raise_conversion_error(tmp_path: Path):
    with pytest.raises(ConversionError):
        convert_sticker(b"not-an-image", tmp_path, "bad")
    with pytest.raises(ConversionError, match="FFmpeg"):
        convert_sticker(_make_animated_webp(), tmp_path, "no_ff", ffmpeg_path="nonexistent_ffmpeg_xyz")
