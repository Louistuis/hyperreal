"""Command line: hyperreal make | generate | upscale | list | status | app"""
from __future__ import annotations

import argparse
import json
import sys

from . import config, generate as gen, library, pipeline, upscale as up
from .prompt import LOOKS


def _gen_args(p: argparse.ArgumentParser) -> None:
    p.add_argument("brief")
    p.add_argument("--look", default="auto", choices=list(LOOKS))
    p.add_argument("--model", default="sunburst", choices=list(config.MODELS))
    p.add_argument("--quality", default="high", choices=config.QUALITIES)
    p.add_argument("--aspect", default="3:2")
    p.add_argument("--megapixels", type=float, default=2.4)
    p.add_argument("--raw", action="store_true", help="send the brief as the prompt, unchanged")


def main() -> None:
    ap = argparse.ArgumentParser(prog="hyperreal", description="Photoreal images: GPT Image 2.6 + SeedVR2.")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("make", help="generate, then upscale")
    _gen_args(p)
    p.add_argument("--upscale", default="2x")
    p.add_argument("--softness", type=float, default=0.0)

    p = sub.add_parser("generate", help="generate only")
    _gen_args(p)
    p.add_argument("-n", type=int, default=1)

    p = sub.add_parser("upscale", help="upscale a library image or a file")
    p.add_argument("image")
    p.add_argument("--scale", default="2x")
    p.add_argument("--softness", type=float, default=0.0)
    p.add_argument("--model", default=None, choices=config.UPSCALE_MODELS)

    sub.add_parser("list", help="newest images")
    sub.add_parser("status", help="check key, storage and models")
    sub.add_parser("app", help="start the app")

    a = ap.parse_args()
    log = lambda line: print(line, file=sys.stderr, flush=True)
    try:
        if a.cmd == "make":
            r = pipeline.make(a.brief, model=a.model, quality=a.quality, aspect=a.aspect,
                              megapixels=a.megapixels, look=a.look, raw_prompt=a.raw,
                              upscale=a.upscale, softness=a.softness, on_stage=log, on_log=log)
        elif a.cmd == "generate":
            r = gen.generate(a.brief, model=a.model, quality=a.quality, aspect=a.aspect,
                             megapixels=a.megapixels, look=a.look, raw_prompt=a.raw, n=a.n)
        elif a.cmd == "upscale":
            r = up.upscale(a.image, scale=a.scale, softness=a.softness, model=a.model, on_log=log)
        elif a.cmd == "list":
            r = [{k: m.get(k) for k in ("id", "kind", "width", "height", "created")}
                 for m in library.list_images(40)]
        elif a.cmd == "status":
            ok, why = config.storage_ready()
            r = {"openai_key_found": bool(config.openai_key()), "storage_ready": ok,
                 "note": why, "library": str(config.LIBRARY)}
        else:
            from .app import run
            run()
            return
    except (gen.GenerateError, up.UpscaleError, FileNotFoundError, ValueError) as e:
        print(f"hyperreal: {e}", file=sys.stderr)
        sys.exit(1)
    print(json.dumps(r, indent=2))


if __name__ == "__main__":
    main()
