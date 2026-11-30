"""The whole run in one call: brief -> photoreal prompt -> generate -> upscale."""
from __future__ import annotations

from . import generate as gen
from . import upscale as up


def make(
    brief: str,
    *,
    model: str = "sunburst",
    quality: str = "high",
    aspect: str = "3:2",
    megapixels: float = 2.4,
    look: str = "auto",
    raw_prompt: bool = False,
    upscale: str = "2x",
    softness: float = 0.0,
    on_stage=None,
    on_log=None,
) -> dict:
    """Returns {"generated": meta, "upscaled": meta or None}."""
    if on_stage:
        on_stage("Generating")
    generated = gen.generate(brief, model=model, quality=quality, aspect=aspect,
                             megapixels=megapixels, look=look, raw_prompt=raw_prompt)[0]
    upscaled = None
    if upscale and str(upscale).lower() not in ("none", "off", "0", "1x"):
        if on_stage:
            on_stage("Upscaling")
        upscaled = up.upscale(generated["id"], scale=upscale, softness=softness, on_log=on_log)
    return {"generated": generated, "upscaled": upscaled}
