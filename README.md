# Hyperreal

Photoreal images on a Mac. Generate with OpenAI GPT Image 2.6 (Sunburst or Flare), then upscale locally with SeedVR2.

> **Status: not maintained.** Built in one sitting on 2026-11-30 and stopped the next day. SeedVR2 is too heavy for the 16 GB MacBook Air it was built on. The code is here for anyone who wants to pick it up. No support, no roadmap.

## What works, what does not

| Part | State |
|---|---|
| SeedVR2 upscaling (512 to 1024 px) | Tested. About 45 s and 7.7 GB peak memory on an M3 Air with 16 GB. |
| SeedVR2 at larger sizes | Not tested. Expect it to need more memory than 16 GB gives comfortably. |
| GPT Image 2.6 generation and edits | Written against the public API docs. Never run with a real key. |
| Native app window, library, import | Tested. |
| MCP server | Handshake, tool list and error paths tested. Upscale path tested through the CLI. |

A full-memory SeedVR2 run hard-reset the test Mac once. The defaults since then are the low-memory path: an 8-bit saved copy of the model, `--low-ram`, 256 px decode tiles and a 2 GB MLX cache limit. `test-upscale.sh` runs an upscale under a watchdog that kills it before memory or swap runs out. Use it before trusting a new size.

## Three ways in

- **App**: a native Rust app (`app/`, tao + wry window over a local Rust engine). Build and install with `app/bundle.sh ~/Applications`.
- **Claude or any MCP client**: `./run.sh mcp` (stdio). Tools: `make_image`, `generate_image`, `edit_image`, `upscale_image`, `list_images`, `view_image`, `status`.
- **Terminal**: `./run.sh make "an old fisherman mending a net at dawn" --look portrait`

`./run.sh` with no arguments serves the same page from Python at http://127.0.0.1:8791.

## Setup

Needs macOS on Apple silicon, [uv](https://docs.astral.sh/uv/) and, for the app, Rust.

```bash
./setup.sh
```

This builds a Python 3.12 env with [mflux](https://github.com/filipstrand/mflux). The first upscale downloads the SeedVR2 3B weights (about 7.3 GB). To make the smaller 8-bit copy the defaults look for:

```bash
"$HYPERREAL_DATA/env/bin/mflux-save" --model seedvr2-3b --quantize 8 --path "$HYPERREAL_DATA/models/seedvr2-3b-q8"
```

### Where things live

| What | Default | Override |
|---|---|---|
| Python env, model weights, Rust build output | `~/Hyperreal/data` | `HYPERREAL_DATA` |
| Finished images and JSON sidecars | `~/Pictures/Hyperreal` | `HYPERREAL_LIBRARY` |

The shell scripts also read a `local.env` file next to them (ignored by git) if you want to keep those two exports there. The app reads the environment it is launched with.

### The OpenAI key

Generation needs your own OpenAI API key. Upscaling does not. Store it in the Keychain (it asks for the key, nothing is written to a file):

```bash
security add-generic-password -U -s hyperreal-openai -a openai -w
```

`OPENAI_API_KEY` in the environment also works and wins over the Keychain.

## How it works

1. `prompt.py` / `engine.rs` turn a short scene into a photoreal prompt (real photograph, lens look, light, materials, no grading or retouching) and pick a size the API accepts.
2. The generation client calls `v1/images/generations` or `v1/images/edits` with `gpt-image-2.6-sunburst` or `gpt-image-2.6-flare`.
3. The upscaler runs `mflux-upscale-seedvr2` in its own process, one at a time behind a file lock, so memory is released after each run.
4. Every image is saved with a sidecar that records how it was made.

The Rust app (`app/src/engine.rs`) and the Python package (`hyperreal/`, used by the MCP server and CLI) implement the same engine twice and share the library folder and sidecar format. Anyone continuing this should fold them into one.

## Notes

- SeedVR2 invents fine detail. In testing it sharpened a real portrait convincingly but made eyes and skin lines crisper than the camera did, and on noisy fabric it drew a pattern that was not there. Check faces and small text. Softness 0.2 to 0.4 is gentler.
- The app and the Python server listen on 127.0.0.1 only, and the Rust server rejects requests from other origins.
- SeedVR2 is Apache-2.0 (ByteDance). mflux is MIT. This project is MIT.
