"""The image library: one file per image plus a JSON sidecar with how it was made."""
from __future__ import annotations

import json
import re
import time
from pathlib import Path

from PIL import Image

from . import config

ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{3,90}$")
EXTS = (".png", ".jpg", ".jpeg", ".webp")


def new_id(label: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", label.lower()).strip("-")[:40] or "image"
    stamp = time.strftime("%Y%m%d-%H%M%S")
    base, n = f"{stamp}-{slug}", 1
    candidate = base
    while any((config.LIBRARY / f"{candidate}{e}").exists() for e in EXTS):
        n += 1
        candidate = f"{base}-{n}"
    return candidate


def image_path(image_id: str) -> Path | None:
    if not ID_RE.match(image_id):
        return None
    for ext in EXTS:
        p = config.LIBRARY / f"{image_id}{ext}"
        if p.exists():
            return p
    return None


def resolve(ref: str) -> Path:
    """Accept a library id or a path to an image file."""
    p = image_path(ref) if ID_RE.match(ref) else None
    if p:
        return p
    path = Path(ref).expanduser()
    if path.is_file() and path.suffix.lower() in EXTS:
        return path
    raise FileNotFoundError(f"No image found for '{ref}'. Give a library id or a path to a PNG, JPEG or WebP file.")


def save_meta(image_id: str, meta: dict) -> dict:
    path = image_path(image_id)
    if path:
        with Image.open(path) as im:
            meta["width"], meta["height"] = im.size
        meta["bytes"] = path.stat().st_size
        meta["file"] = str(path)
    meta["id"] = image_id
    meta.setdefault("created", time.strftime("%Y-%m-%dT%H:%M:%S"))
    (config.LIBRARY / f"{image_id}.json").write_text(json.dumps(meta, indent=2))
    return meta


def get(image_id: str) -> dict | None:
    if not ID_RE.match(image_id):
        return None
    side = config.LIBRARY / f"{image_id}.json"
    if side.exists():
        try:
            return json.loads(side.read_text())
        except json.JSONDecodeError:
            pass
    return save_meta(image_id, {"kind": "import"}) if image_path(image_id) else None


def list_images(limit: int = 200) -> list[dict]:
    if not config.LIBRARY.exists():
        return []
    items = []
    for p in config.LIBRARY.iterdir():
        if p.suffix.lower() in EXTS and ID_RE.match(p.stem):
            meta = get(p.stem)
            if meta:
                items.append(meta)
    items.sort(key=lambda m: m.get("created", ""), reverse=True)
    return items[:limit]


def thumbnail(image_id: str, edge: int = 640) -> Path | None:
    src = image_path(image_id)
    if not src:
        return None
    cache = config.LIBRARY / ".thumbs"
    cache.mkdir(exist_ok=True)
    out = cache / f"{image_id}-{edge}.jpg"
    if not out.exists() or out.stat().st_mtime < src.stat().st_mtime:
        with Image.open(src) as im:
            im = im.convert("RGB")
            im.thumbnail((edge, edge), Image.LANCZOS)
            im.save(out, "JPEG", quality=86)
    return out
