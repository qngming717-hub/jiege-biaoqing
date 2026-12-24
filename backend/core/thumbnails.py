"""First-frame PNG thumbnail helper with private cache headers."""
from __future__ import annotations

import io
from pathlib import Path

from fastapi import HTTPException
from fastapi.responses import Response
from PIL import Image, ImageOps

PRIVATE_HEADERS = {
    "Cache-Control": "private, no-store",
    "Referrer-Policy": "no-referrer",
    "X-Robots-Tag": "noindex",
}


def thumbnail_response(path: Path, headers: dict[str, str]) -> Response:
    try:
        with Image.open(path) as source, io.BytesIO() as output:
            frame = ImageOps.exif_transpose(source).convert("RGBA")
            frame.thumbnail((256, 256), Image.Resampling.LANCZOS)
            frame.save(output, format="PNG")
            return Response(output.getvalue(), media_type="image/png", headers=headers)
    except (OSError, Image.DecompressionBombError) as exc:
        raise HTTPException(status_code=404, detail="No preview available", headers=headers) from exc
