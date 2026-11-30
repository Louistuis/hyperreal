"""Paths and settings. Heavy data lives in HYPERREAL_DATA; code lives in the repo."""
from __future__ import annotations

import os
import subprocess
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent

# Heavy data (Python env, model weights). Override with HYPERREAL_DATA.
DATA = Path(os.environ.get("HYPERREAL_DATA") or Path.home() / "Hyperreal" / "data")
# Finished images. Override with HYPERREAL_LIBRARY.
LIBRARY = Path(os.environ.get("HYPERREAL_LIBRARY") or Path.home() / "Pictures" / "Hyperreal")

HF_HOME = DATA / "hf"
ENV_BIN = DATA / "env" / "bin"
UPSCALE_BIN = ENV_BIN / "mflux-upscale-seedvr2"

KEYCHAIN_SERVICE = "hyperreal-openai"
OPENAI_BASE = os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1").rstrip("/")

MODELS = {
    "sunburst": "gpt-image-2.6-sunburst",  # highest detail
    "flare": "gpt-image-2.6-flare",        # fastest
}
QUALITIES = ("auto", "low", "medium", "high", "xhigh", "max")
UPSCALE_MODELS = ("seedvr2-3b", "seedvr2-7b")
DEFAULT_UPSCALE_MODEL = os.environ.get("HYPERREAL_UPSCALE_MODEL", "seedvr2-3b")

APP_HOST = "127.0.0.1"
APP_PORT = int(os.environ.get("HYPERREAL_PORT", "8791"))


def openai_key() -> str | None:
    """The key comes from OPENAI_API_KEY, or from the macOS Keychain item
    named `hyperreal-openai`. It is never written to disk by this app."""
    key = os.environ.get("OPENAI_API_KEY")
    if key:
        return key.strip()
    try:
        out = subprocess.run(
            ["security", "find-generic-password", "-s", KEYCHAIN_SERVICE, "-w"],
            capture_output=True, text=True, timeout=10,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    return out.stdout.strip() or None if out.returncode == 0 else None


def storage_ready() -> tuple[bool, str]:
    if not DATA.exists():
        return False, f"Model folder not found: {DATA}. Is its drive connected?"
    if not UPSCALE_BIN.exists():
        return False, f"Upscaler not installed at {UPSCALE_BIN}. Run setup.sh."
    try:
        LIBRARY.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        return False, f"Cannot write to the library folder {LIBRARY}: {e}"
    return True, "ok"
