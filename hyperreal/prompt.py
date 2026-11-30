"""Photoreal prompt director.

Turns a short brief into a prompt that reads like a description of a real
photograph. It follows OpenAI's image prompting advice: say it is a real
photograph, name framing, materials and light, treat camera specs as look cues,
and ask for no heavy retouching or grading.
"""
from __future__ import annotations

BASE = (
    "A real photograph, photorealistic, as captured by a camera. "
    "Natural, physically plausible light and shadows. "
    "True-to-life colour with no cinematic grading, no HDR look, no heavy retouching. "
    "Real surface detail: fine texture, small imperfections, natural wear. "
    "Correct anatomy, perspective and scale. No text, watermark, border or logo unless asked for."
)

LOOKS: dict[str, str] = {
    "auto": "",
    "portrait": (
        "Portrait framing, eyes sharp, 85mm lens look with shallow depth of field. "
        "Real skin: visible pores, fine hairs, slight unevenness, no smoothing or beauty filter. "
        "Soft directional window light with gentle falloff, natural catchlights in the eyes."
    ),
    "product": (
        "Studio product photograph, 100mm macro lens look, the whole product in sharp focus. "
        "Large softbox key light with a soft gradient reflection, clean contact shadow on the surface. "
        "Accurate materials: brushed metal grain, glass refraction, soft plastic sheen, fabric weave."
    ),
    "landscape": (
        "Wide landscape photograph, 24mm lens look, deep focus from foreground to horizon. "
        "Real atmosphere: haze with distance, natural sky gradient, believable cloud structure. "
        "Fine detail in rock, foliage and water, nothing oversaturated."
    ),
    "street": (
        "Candid street photograph, 35mm lens look, handheld, natural moment. "
        "Available light only, mixed colour temperatures, real reflections on wet or worn surfaces. "
        "Slight sensor grain, imperfect framing, people unposed."
    ),
    "food": (
        "Food photograph, 50mm lens look at a three-quarter angle, shallow depth of field. "
        "Soft daylight from the side, real moisture, steam, crumbs and uneven edges. "
        "Natural tableware with small marks of use."
    ),
    "interior": (
        "Interior photograph, 24mm lens look with straight verticals, deep focus. "
        "Daylight through the windows mixed with warm practical lamps, soft bounce on the walls. "
        "Lived-in detail: fabric creases, wood grain, slight dust in the light."
    ),
    "macro": (
        "Macro photograph at close focus, very shallow depth of field with a smooth falloff. "
        "Microscopic surface detail: fibres, droplets, scratches, pollen. "
        "Soft diffused light, no ring-flash look."
    ),
    "wildlife": (
        "Wildlife photograph, 400mm telephoto lens look, subject isolated from a soft background. "
        "Sharp eye, individual fur or feather strands, natural behaviour. "
        "Early or late daylight, real habitat."
    ),
}


def direct(brief: str, look: str = "auto", extra: str = "") -> str:
    """Build the final prompt from a brief. Unknown looks fall back to auto."""
    brief = " ".join(brief.split())
    if not brief:
        raise ValueError("The brief is empty.")
    parts = [brief.rstrip(".") + ".", LOOKS.get(look, ""), extra.strip(), BASE]
    return " ".join(p for p in parts if p)


def size_for(aspect: str = "3:2", megapixels: float = 2.4) -> str:
    """Pick a WxH the API accepts: edges are multiples of 16, longest edge at
    most 3840, total pixels between 655,360 and 8,294,400, aspect within 1:3 to 3:1."""
    try:
        a, b = (float(x) for x in aspect.lower().replace("x", ":").split(":"))
        ratio = a / b
    except (ValueError, ZeroDivisionError):
        raise ValueError(f"Bad aspect '{aspect}'. Use a form like 3:2, 16:9 or 1:1.") from None
    if not (1 / 3 <= ratio <= 3):
        raise ValueError("Aspect must be between 1:3 and 3:1.")
    pixels = min(max(megapixels * 1_000_000, 655_360), 8_294_400)
    h = (pixels / ratio) ** 0.5
    w = h * ratio
    scale = min(1.0, 3840 / max(w, h))
    w, h = int(w * scale) // 16 * 16, int(h * scale) // 16 * 16
    while w * h > 8_294_400:
        if w >= h:
            w -= 16
        else:
            h -= 16
    while w * h < 655_360:
        if w <= h * ratio:
            w += 16
        else:
            h += 16
    return f"{w}x{h}"
