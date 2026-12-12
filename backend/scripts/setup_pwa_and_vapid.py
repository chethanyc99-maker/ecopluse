"""Utility script to generate VAPID keys in backend/.env and crisp RGBA PNG PWA icons.

Run from backend/:
    python scripts/setup_pwa_and_vapid.py
"""

from __future__ import annotations

import json
import math
from pathlib import Path
import secrets
import struct
import sys
import zlib

BACKEND_DIR = Path(__file__).resolve().parent.parent
PROJECT_ROOT = BACKEND_DIR.parent
sys.path.insert(0, str(BACKEND_DIR))

from app.services.push_service import generate_vapid_keypair  # noqa: E402


def _encode_png_rgba(width: int, height: int, rgba_bytes: bytes) -> bytes:
    """Encode raw RGBA pixel buffer into a valid compressed PNG image using stdlib zlib."""
    def _chunk(tag: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(tag + data) & 0xFFFFFFFF
        return struct.pack("!I", len(data)) + tag + data + struct.pack("!I", crc)

    raw_rows = bytearray()
    stride = width * 4
    for y in range(height):
        raw_rows.append(0)
        start = y * stride
        raw_rows.extend(rgba_bytes[start : start + stride])

    ihdr = struct.pack("!IIBBBBB", width, height, 8, 6, 0, 0, 0)
    idat = zlib.compress(bytes(raw_rows), level=6)
    return (
        b"\x89PNG\r\n\x1a\n"
        + _chunk(b"IHDR", ihdr)
        + _chunk(b"IDAT", idat)
        + _chunk(b"IEND", b"")
    )


def _render_greenpulse_icon(size: int) -> bytes:
    """Render an emerald/cyan circular radar + pulse emblem for GreenPulse AI."""
    buf = bytearray(size * size * 4)
    cx = (size - 1) / 2.0
    cy = (size - 1) / 2.0
    outer_r = size * 0.44
    inner_r = size * 0.31

    for y in range(size):
        for x in range(size):
            dx = (x - cx) / max(size * 0.5, 1.0)
            dy = (y - cy) / max(size * 0.5, 1.0)
            dist = math.hypot(x - cx, y - cy)

            # Deep forest gradient background (#071512 -> #10231E)
            r, g, b, a = 7, 21, 18, 255
            if abs(dist - outer_r) <= max(2.2, size * 0.018):
                r, g, b = 24, 201, 149  # #18C995 primary emerald ring
            elif abs(dist - inner_r) <= max(1.8, size * 0.012):
                r, g, b = 54, 191, 196  # #36BFC4 teal inner ring
            elif dist < size * 0.14:
                r, g, b = 24, 201, 149

            # Crisp horizontal pulse line across center
            if abs(dy) <= 0.04 and -0.30 <= dx <= 0.30:
                r, g, b = 232, 245, 239

            idx = (y * size + x) * 4
            buf[idx] = r
            buf[idx + 1] = g
            buf[idx + 2] = b
            buf[idx + 3] = a
    return _encode_png_rgba(size, size, bytes(buf))


def ensure_pwa_png_icons() -> list[Path]:
    icons_dir = PROJECT_ROOT / "frontend" / "public" / "icons"
    icons_dir.mkdir(parents=True, exist_ok=True)
    outputs = [
        (icons_dir / "icon-192.png", 192),
        (icons_dir / "icon-512.png", 512),
        (icons_dir / "apple-touch-icon.png", 180),
        (icons_dir / "badge-96.png", 96),
    ]
    created: list[Path] = []
    for path, px in outputs:
        path.write_bytes(_render_greenpulse_icon(px))
        created.append(path)

    manifest_path = PROJECT_ROOT / "frontend" / "public" / "manifest.webmanifest"
    if manifest_path.is_file():
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        existing_srcs = {i.get("src") for i in manifest.get("icons", [])}
        png_entries = [
            {"src": "/icons/icon-192.png", "sizes": "192x192", "type": "image/png", "purpose": "any"},
            {"src": "/icons/icon-512.png", "sizes": "512x512", "type": "image/png", "purpose": "any"},
            {"src": "/icons/icon-512.png", "sizes": "512x512", "type": "image/png", "purpose": "maskable"},
        ]
        for item in png_entries:
            if item["src"] not in existing_srcs:
                manifest.setdefault("icons", []).insert(0, item)
        manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")

    return created


def ensure_backend_env_vapid() -> bool:
    env_path = BACKEND_DIR / ".env"
    existing_lines = env_path.read_text(encoding="utf-8").splitlines() if env_path.exists() else []
    env_map = {}
    for line in existing_lines:
        if "=" in line and not line.strip().startswith("#"):
            k, v = line.split("=", 1)
            env_map[k.strip()] = v.strip()

    if env_map.get("VAPID_PUBLIC_KEY") and env_map.get("VAPID_PRIVATE_KEY"):
        return False

    pair = generate_vapid_keypair()
    additions = [
        f"VAPID_PUBLIC_KEY={pair['public_key']}",
        f"VAPID_PRIVATE_KEY={pair['private_key']}",
        "VAPID_SUBJECT=mailto:alerts@ecopulse.local",
        f"PUSH_ADMIN_TOKEN={secrets.token_urlsafe(24)}",
    ]
    new_text = "\n".join(existing_lines + [""] + additions) + "\n"
    env_path.write_text(new_text, encoding="utf-8")
    return True


if __name__ == "__main__":
    icons = ensure_pwa_png_icons()
    added_vapid = ensure_backend_env_vapid()
    print(f"Generated {len(icons)} PNG PWA icon asset(s) under frontend/public/icons/.")
    if added_vapid:
        print("Appended fresh VAPID_PUBLIC_KEY, VAPID_PRIVATE_KEY, VAPID_SUBJECT & PUSH_ADMIN_TOKEN to backend/.env (never printed for safety).")
    else:
        print("VAPID keys already present in backend/.env; skipped overwrite.")
