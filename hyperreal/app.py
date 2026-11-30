"""The app: a local web UI on 127.0.0.1. Jobs run in the background and the page polls them."""
from __future__ import annotations

import re
import subprocess
import threading
import time
import uuid
from urllib.parse import unquote
from concurrent.futures import ThreadPoolExecutor

import uvicorn
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field

from . import config, generate as gen, library, pipeline, upscale as up
from .prompt import LOOKS, direct, size_for

app = FastAPI(title="Hyperreal", docs_url=None, redoc_url=None)
pool = ThreadPoolExecutor(max_workers=3)
jobs: dict[str, dict] = {}
jobs_lock = threading.Lock()
PROGRESS = re.compile(r"(\d{1,3})%")


def _start(kind: str, label: str, fn) -> dict:
    job = {"id": uuid.uuid4().hex[:12], "kind": kind, "label": label[:120], "state": "running",
           "stage": "Starting", "log": "", "percent": None, "result": None, "error": None,
           "started": time.time()}
    with jobs_lock:
        jobs[job["id"]] = job
        for old in sorted(jobs.values(), key=lambda j: j["started"])[:-40]:
            jobs.pop(old["id"], None)

    def stage(s: str) -> None:
        job["stage"], job["percent"] = s, None

    def log(line: str) -> None:
        job["log"] = line[-160:]
        m = PROGRESS.search(line)
        if m:
            job["percent"] = min(100, int(m.group(1)))

    def run() -> None:
        try:
            job["result"] = fn(stage, log)
            job["state"] = "done"
        except Exception as e:
            job["state"], job["error"] = "failed", str(e)[:900]
        job["seconds"] = round(time.time() - job["started"], 1)

    pool.submit(run)
    return job


class MakeBody(BaseModel):
    brief: str = Field(min_length=1, max_length=8000)
    look: str = "auto"
    model: str = "sunburst"
    quality: str = "high"
    aspect: str = "3:2"
    megapixels: float = Field(2.4, ge=0.6, le=8.3)
    raw_prompt: bool = False
    upscale: str = "2x"
    softness: float = Field(0.0, ge=0.0, le=1.0)


class UpscaleBody(BaseModel):
    image: str
    scale: str = "2x"
    softness: float = Field(0.0, ge=0.0, le=1.0)
    model: str | None = None


class EditBody(BaseModel):
    image: str
    instruction: str = Field(min_length=1, max_length=8000)
    model: str = "sunburst"
    quality: str = "high"


@app.get("/")
def index():
    return FileResponse(config.REPO / "web" / "index.html", headers={"Cache-Control": "no-store"})


@app.get("/api/status")
def status():
    ok, why = config.storage_ready()
    return {"key": bool(config.openai_key()), "storage": ok, "note": why,
            "library": str(config.LIBRARY), "looks": list(LOOKS),
            "models": list(config.MODELS), "qualities": list(config.QUALITIES),
            "keychain_service": config.KEYCHAIN_SERVICE}


@app.get("/api/library")
def lib():
    return library.list_images(300)


@app.post("/api/preview-prompt")
def preview_prompt(b: MakeBody):
    try:
        return {"prompt": b.brief.strip() if b.raw_prompt else direct(b.brief, b.look),
                "size": size_for(b.aspect, b.megapixels)}
    except ValueError as e:
        raise HTTPException(400, str(e)) from None


@app.post("/api/make")
def make(b: MakeBody):
    if b.look not in LOOKS:
        raise HTTPException(400, "Unknown look.")
    if not config.openai_key():
        raise HTTPException(400, "No OpenAI API key found. See the key note in the app.")
    return _start("make", b.brief, lambda stage, log: pipeline.make(
        b.brief, model=b.model, quality=b.quality, aspect=b.aspect, megapixels=b.megapixels,
        look=b.look, raw_prompt=b.raw_prompt, upscale=b.upscale, softness=b.softness,
        on_stage=stage, on_log=log))


@app.post("/api/upscale")
def upscale(b: UpscaleBody):
    if not library.image_path(b.image):
        raise HTTPException(404, "No such image.")

    def run(stage, log):
        stage("Upscaling")
        return {"upscaled": up.upscale(b.image, scale=b.scale, softness=b.softness,
                                       model=b.model, on_log=log)}
    return _start("upscale", f"Upscale {b.scale}", run)


@app.post("/api/edit")
def edit(b: EditBody):
    if not library.image_path(b.image):
        raise HTTPException(404, "No such image.")
    if not config.openai_key():
        raise HTTPException(400, "No OpenAI API key found. See the key note in the app.")

    def run(stage, log):
        stage("Editing")
        return {"generated": gen.edit([b.image], b.instruction, model=b.model, quality=b.quality)[0]}
    return _start("edit", b.instruction, run)


@app.post("/api/import")
async def import_image(request: Request):
    name = unquote(request.headers.get("x-filename", "image.png"))
    ext = "." + name.rsplit(".", 1)[-1].lower() if "." in name else ""
    if ext not in library.EXTS:
        raise HTTPException(400, "Use a PNG, JPEG or WebP file.")
    data = await request.body()
    if len(data) > 80 * 1024 * 1024:
        raise HTTPException(400, "That file is over 80 MB.")
    config.LIBRARY.mkdir(parents=True, exist_ok=True)
    image_id = library.new_id(name.rsplit(".", 1)[0])
    (config.LIBRARY / f"{image_id}{ext}").write_bytes(data)
    try:
        return library.save_meta(image_id, {"kind": "import", "brief": name})
    except Exception:
        (config.LIBRARY / f"{image_id}{ext}").unlink(missing_ok=True)
        raise HTTPException(400, "That file is not a readable image.") from None


class RevealBody(BaseModel):
    image: str
    open: bool = False


@app.post("/api/reveal")
def reveal(b: RevealBody):
    p = library.image_path(b.image)
    if not p:
        raise HTTPException(404, "No such image.")
    subprocess.Popen(["/usr/bin/open", "--" if b.open else "-R", str(p)])
    return {"ok": True}


@app.get("/api/jobs")
def list_jobs():
    return sorted(jobs.values(), key=lambda j: j["started"], reverse=True)[:12]


@app.get("/api/jobs/{job_id}")
def job(job_id: str):
    j = jobs.get(job_id)
    if not j:
        raise HTTPException(404, "No such job.")
    return j


@app.get("/img/{image_id}")
def img(image_id: str):
    p = library.image_path(image_id)
    if not p:
        raise HTTPException(404)
    return FileResponse(p, headers={"Cache-Control": "private, max-age=3600"})


@app.get("/thumb/{image_id}")
def thumb(image_id: str, edge: int = 640):
    p = library.thumbnail(image_id, 1600 if edge > 640 else 640)
    if not p:
        raise HTTPException(404)
    return FileResponse(p, headers={"Cache-Control": "private, max-age=3600"})


@app.exception_handler(Exception)
async def oops(_, exc: Exception):
    return JSONResponse({"detail": str(exc)[:400]}, status_code=500)


def run() -> None:
    uvicorn.run(app, host=config.APP_HOST, port=config.APP_PORT, log_level="warning")


if __name__ == "__main__":
    run()
