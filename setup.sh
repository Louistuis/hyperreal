#!/bin/bash
# Build (or rebuild) the Python env on the RAID. Safe to run again.
set -e
[ -f "$(dirname "$0")/local.env" ] && . "$(dirname "$0")/local.env"
D="${HYPERREAL_DATA:-$HOME/Hyperreal/data}"
mkdir -p "$D/hf" "$D/uv-cache"
cd "$(dirname "$0")"
UV_CACHE_DIR="$D/uv-cache" UV_PROJECT_ENVIRONMENT="$D/env" UV_LINK_MODE=copy uv sync --python 3.12
echo "Done. Start the app with ./run.sh"
