"""Local upscaling with SeedVR2 (mflux, MLX on Apple silicon).

Each upscale runs in its own process so the model's memory is fully released
afterwards, and a file lock keeps it to one at a time on a 16 GB Mac.
"""
from __future__ import annotations

import fcntl
import os
import random
import subprocess
import time
from pathlib import Path

from PIL import Image

from . import config, library


class UpscaleError(RuntimeError):
    pass


def _parse_scale(scale: str | int | float) -> str:
    s = str(scale).lower().strip()
    if s.endswith("x"):
        factor = float(s[:-1])
        if not 1 < factor <= 8:
            raise UpscaleError("Scale must be above 1x and at most 8x.")
        return f"{factor:g}x"
    edge = int(float(s))
    if not 256 <= edge <= 8192:
        raise UpscaleError("A pixel target is the shortest edge, between 256 and 8192.")
    return str(edge)


def upscale(
    image: str,
    *,
    scale: str | int = "2x",
    softness: float = 0.0,
    model: str | None = None,
    seed: int | None = None,
    low_ram: bool | None = None,
    on_log=None,
) -> dict:
    """Upscale a library image or a file. Returns the new image's metadata."""
    ok, why = config.storage_ready()
    if not ok:
        raise UpscaleError(why)
    src = library.resolve(image)
    model = model or config.DEFAULT_UPSCALE_MODEL
    if model not in config.UPSCALE_MODELS:
        raise UpscaleError(f"Unknown upscale model '{model}'. Use one of {', '.join(config.UPSCALE_MODELS)}.")
    resolution = _parse_scale(scale)
    seed = random.randint(1, 2**31 - 1) if seed is None else int(seed)
    with Image.open(src) as im:
        w, h = im.size
    if low_ram is None:
        # Large outputs on a 16 GB machine need the tiled, low-memory path.
        factor = float(resolution[:-1]) if resolution.endswith("x") else int(resolution) / min(w, h)
        low_ram = (w * h * factor * factor) > 12_000_000

    image_id = library.new_id(f"{src.stem[16:] or src.stem}-up{resolution}")
    out = config.LIBRARY / f"{image_id}.png"
    # Prefer the saved 8-bit copy: smaller to load, same output in testing (7.7 GB peak, 2026-12-01).
    saved = config.DATA / "models" / f"{model}-q8"
    model_args = ["--model", str(saved), "--base-model", model] if saved.is_dir() else ["--model", model]
    cmd = [str(config.UPSCALE_BIN), *model_args, "--image-path", str(src),
           "--resolution", resolution, "--seed", str(seed), "--output", str(out),
           "--softness", f"{max(0.0, min(float(softness), 1.0)):g}"]
    # Always the low-memory path: a full-memory run reset this 16 GB Mac once.
    cmd += ["--low-ram", "--vae-tile-size", "256", "--mlx-cache-limit-gb", "2"]
    env = dict(os.environ, HF_HOME=str(config.HF_HOME), HF_HUB_ENABLE_HF_TRANSFER="1",
               PYTHONUNBUFFERED="1")

    started = time.time()
    lock_path = config.DATA / "upscale.lock"
    with open(lock_path, "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        proc = subprocess.Popen(cmd, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                text=True, errors="replace")
        tail: list[str] = []
        assert proc.stdout
        for line in proc.stdout:
            line = line.strip()
            if line:
                tail = (tail + [line])[-25:]
                if on_log:
                    on_log(line)
        code = proc.wait()
    if code != 0 or not out.exists():
        raise UpscaleError(f"SeedVR2 failed (exit {code}).\n" + "\n".join(tail[-12:]))

    parent = src.stem if library.image_path(src.stem) == src else None
    return library.save_meta(image_id, {
        "kind": "upscaled", "parent": parent, "source_file": str(src), "upscale_model": model,
        "scale": resolution, "softness": softness, "seed": seed, "low_ram": low_ram,
        "source_size": [w, h], "seconds": round(time.time() - started, 1),
        "brief": (library.get(parent) or {}).get("brief") if parent else Path(src).name,
    })
