"""Zone 2 (Local-First): Offline SVG QR code generation using pure-Python segno."""
from __future__ import annotations

import io
import segno


def generate_qr_svg(content: str, *, scale: int = 6, border: int = 2) -> bytes:
    """Generate crisp offline SVG QR code bytes (zero external CDN requests)."""
    qr = segno.make(content, error="m")
    buf = io.BytesIO()
    qr.save(
        buf,
        kind="svg",
        scale=scale,
        border=border,
        xmldecl=False,
        svgclass="lan-qr-svg",
        dark="#0f172a",
        light="#ffffff",
    )
    return buf.getvalue()
