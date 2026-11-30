"""GPT Image 2.6 (Sunburst and Flare) through OpenAI's Images API."""
from __future__ import annotations

import base64
import mimetypes
import time
from pathlib import Path

import httpx

from . import config, library, prompt as director


class GenerateError(RuntimeError):
    pass


def _client() -> httpx.Client:
    key = config.openai_key()
    if not key:
        raise GenerateError(
            "No OpenAI API key found. Set OPENAI_API_KEY, or add a Keychain item named "
            f"'{config.KEYCHAIN_SERVICE}' (see the README)."
        )
    return httpx.Client(
        base_url=config.OPENAI_BASE,
        headers={"Authorization": f"Bearer {key}"},
        timeout=httpx.Timeout(600.0, connect=20.0),
    )


def _check(resp: httpx.Response) -> dict:
    if resp.status_code >= 400:
        try:
            msg = resp.json().get("error", {}).get("message", resp.text)
        except ValueError:
            msg = resp.text
        raise GenerateError(f"OpenAI returned {resp.status_code}: {msg[:600]}")
    return resp.json()


def _model_id(model: str) -> str:
    if model in config.MODELS:
        return config.MODELS[model]
    if model in config.MODELS.values():
        return model
    raise GenerateError(f"Unknown model '{model}'. Use 'sunburst' or 'flare'.")


def _store(data: dict, label: str, meta: dict, started: float) -> list[dict]:
    out = []
    for item in data.get("data", []):
        b64 = item.get("b64_json")
        if not b64:
            continue
        image_id = library.new_id(label)
        (config.LIBRARY / f"{image_id}.png").write_bytes(base64.b64decode(b64))
        m = dict(meta, seconds=round(time.time() - started, 1), usage=data.get("usage"))
        if item.get("revised_prompt"):
            m["revised_prompt"] = item["revised_prompt"]
        out.append(library.save_meta(image_id, m))
    if not out:
        raise GenerateError("OpenAI returned no image data.")
    return out


def generate(
    brief: str,
    *,
    model: str = "sunburst",
    quality: str = "high",
    aspect: str = "3:2",
    megapixels: float = 2.4,
    look: str = "auto",
    raw_prompt: bool = False,
    n: int = 1,
) -> list[dict]:
    """Generate images and save them to the library. Returns their metadata."""
    if quality not in config.QUALITIES:
        raise GenerateError(f"Unknown quality '{quality}'. Use one of {', '.join(config.QUALITIES)}.")
    final = brief.strip() if raw_prompt else director.direct(brief, look)
    size = director.size_for(aspect, megapixels)
    body = {
        "model": _model_id(model),
        "prompt": final,
        "size": size,
        "quality": quality,
        "output_format": "png",
        "n": max(1, min(int(n), 4)),
    }
    config.LIBRARY.mkdir(parents=True, exist_ok=True)
    started = time.time()
    with _client() as c:
        data = _check(c.post("/images/generations", json=body))
    meta = {"kind": "generated", "brief": brief, "prompt": final, "model": body["model"],
            "quality": quality, "aspect": aspect, "look": look, "requested_size": size}
    return _store(data, brief, meta, started)


def edit(
    images: list[str],
    instruction: str,
    *,
    model: str = "sunburst",
    quality: str = "high",
    size: str = "auto",
) -> list[dict]:
    """Edit or combine existing images. `images` are library ids or file paths."""
    paths = [library.resolve(ref) for ref in images]
    if not paths:
        raise GenerateError("Give at least one image to edit.")
    files = []
    for p in paths:
        mime = mimetypes.guess_type(p.name)[0] or "image/png"
        files.append(("image[]", (p.name, p.read_bytes(), mime)))
    form = {"model": _model_id(model), "prompt": instruction.strip(), "quality": quality,
            "size": size, "output_format": "png"}
    started = time.time()
    with _client() as c:
        data = _check(c.post("/images/edits", data=form, files=files))
    meta = {"kind": "edited", "brief": instruction, "prompt": instruction, "model": form["model"],
            "quality": quality, "parents": [Path(p).stem for p in paths]}
    return _store(data, instruction, meta, started)
