"""MCP server: lets Claude generate, edit and upscale images on this Mac.

Runs over stdio. Nothing may print to stdout except the protocol itself.
"""
from __future__ import annotations

import io
import json

from mcp.server.mcpserver import Image as McpImage
from mcp.server.mcpserver import MCPServer
from PIL import Image

from . import config, generate as gen, library, pipeline, upscale as up
from .prompt import LOOKS

INSTRUCTIONS = f"""Hyperreal makes photorealistic images on the user's Mac.
It generates with OpenAI GPT Image 2.6 (sunburst = highest detail, flare = fastest) and
upscales locally with SeedVR2. Images are saved in {config.LIBRARY}.

How to get the best result:
- For a new image, call make_image. It writes a photoreal prompt from your brief, generates, then upscales.
- Write the brief as a concrete scene: subject, action, place, time of day, light, materials, framing.
  Describe what a camera would see. Avoid mood words, art styles and quality tags.
- Pick the look that fits (portrait, product, landscape, street, food, interior, macro, wildlife), or auto.
- Change one thing at a time between tries and restate what must stay the same.
- Use raw_prompt=true only when you have written the complete prompt yourself.
- Generation costs the user money per image. Do not generate variations nobody asked for.
- Upscaling is free but slow (minutes) and runs one at a time. 2x is the default; go higher only when asked.
- SeedVR2 can invent fine detail. For faces and small text, prefer softness 0.2 to 0.4 and tell the user to check them.
- Every tool returns a small preview. Look at it and say plainly what worked and what did not."""

server = MCPServer(name="hyperreal", title="Hyperreal", instructions=INSTRUCTIONS, version="0.1.0")


def _preview(image_id: str, edge: int = 1024) -> McpImage | None:
    path = library.image_path(image_id)
    if not path:
        return None
    with Image.open(path) as im:
        im = im.convert("RGB")
        im.thumbnail((edge, edge), Image.LANCZOS)
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=82)
    return McpImage(data=buf.getvalue(), format="jpeg")


def _brief(meta: dict) -> dict:
    keep = ("id", "kind", "file", "width", "height", "model", "quality", "prompt", "scale",
            "upscale_model", "softness", "seed", "parent", "seconds", "created")
    return {k: meta[k] for k in keep if meta.get(k) is not None}


def _result(metas: list[dict], show: str | None = None) -> list:
    out: list = [json.dumps([_brief(m) for m in metas], indent=2)]
    img = _preview(show or metas[-1]["id"])
    if img:
        out.append(img)
    return out


def _fail(e: Exception) -> list:
    return [f"Failed: {e}"]


@server.tool(title="Make image")
def make_image(
    brief: str,
    look: str = "auto",
    model: str = "sunburst",
    quality: str = "high",
    aspect: str = "3:2",
    megapixels: float = 2.4,
    upscale: str = "2x",
    softness: float = 0.0,
    raw_prompt: bool = False,
) -> list:
    """Generate a photorealistic image and upscale it, in one step.

    brief: the scene in plain words. look: one of auto, portrait, product, landscape, street,
    food, interior, macro, wildlife. model: sunburst (best) or flare (fast). quality: low, medium,
    high, xhigh or max. aspect: like 3:2, 16:9, 4:5, 1:1 (between 1:3 and 3:1). megapixels: size
    of the generated image before upscaling, 0.7 to 8.3. upscale: none, 2x, 3x or 4x.
    softness: 0 to 1, higher is gentler on invented detail."""
    try:
        if look not in LOOKS:
            return [f"Unknown look '{look}'. Use one of: {', '.join(LOOKS)}."]
        r = pipeline.make(brief, model=model, quality=quality, aspect=aspect, megapixels=megapixels,
                          look=look, raw_prompt=raw_prompt, upscale=upscale, softness=softness)
        return _result([m for m in (r["generated"], r["upscaled"]) if m])
    except Exception as e:  # reported to the model, not raised into the transport
        return _fail(e)


@server.tool(title="Generate image")
def generate_image(
    brief: str,
    look: str = "auto",
    model: str = "sunburst",
    quality: str = "high",
    aspect: str = "3:2",
    megapixels: float = 2.4,
    raw_prompt: bool = False,
    count: int = 1,
) -> list:
    """Generate without upscaling. Use it to try a composition cheaply (flare, medium quality)
    before spending on a final. count: 1 to 4 images."""
    try:
        metas = gen.generate(brief, model=model, quality=quality, aspect=aspect,
                             megapixels=megapixels, look=look, raw_prompt=raw_prompt, n=count)
        return _result(metas)
    except Exception as e:
        return _fail(e)


@server.tool(title="Edit image")
def edit_image(images: list[str], instruction: str, model: str = "sunburst", quality: str = "high") -> list:
    """Edit one image, or combine several, with GPT Image 2.6. images: library ids or file paths.
    instruction: what to change and what must stay exactly the same."""
    try:
        return _result(gen.edit(images, instruction, model=model, quality=quality))
    except Exception as e:
        return _fail(e)


@server.tool(title="Upscale image")
def upscale_image(image: str, scale: str = "2x", softness: float = 0.0, upscale_model: str = "") -> list:
    """Upscale any image locally with SeedVR2. image: a library id or a path to a PNG, JPEG or
    WebP file. scale: a factor like 2x or 4x, or the target shortest edge in pixels.
    upscale_model: seedvr2-3b (default) or seedvr2-7b (heavier, may not fit in 16 GB).
    This takes minutes."""
    try:
        return _result([up.upscale(image, scale=scale, softness=softness, model=upscale_model or None)])
    except Exception as e:
        return _fail(e)


@server.tool(title="List images")
def list_images(limit: int = 20) -> str:
    """List the newest images in the library with how each was made."""
    return json.dumps([_brief(m) for m in library.list_images(max(1, min(limit, 100)))], indent=2)


@server.tool(title="View image")
def view_image(image: str) -> list:
    """Show a preview of a library image, with its details."""
    meta = library.get(image)
    if not meta:
        return [f"No image with id '{image}'."]
    return _result([meta])


@server.tool(title="Status")
def status() -> str:
    """Check that the API key, the upscaler and the storage are ready."""
    ok, why = config.storage_ready()
    weights = [p.name for p in (config.HF_HOME / "hub").glob("models--*")] if (config.HF_HOME / "hub").exists() else []
    return json.dumps({
        "openai_key_found": bool(config.openai_key()),
        "storage_ready": ok, "storage_note": why,
        "library": str(config.LIBRARY), "downloaded_models": weights,
        "default_upscale_model": config.DEFAULT_UPSCALE_MODEL,
        "app_url": f"http://{config.APP_HOST}:{config.APP_PORT}",
    }, indent=2)


def main() -> None:
    server.run("stdio")


if __name__ == "__main__":
    main()
