#!/bin/bash
# Start the Hyperreal app. Usage: ./run.sh [app|mcp|make|generate|upscale|list|status] ...
[ -f "$(dirname "$0")/local.env" ] && . "$(dirname "$0")/local.env"
D="${HYPERREAL_DATA:-$HOME/Hyperreal/data}"
if [ ! -x "$D/env/bin/python" ]; then echo "Hyperreal: Python env not found at $D/env. Run ./setup.sh to rebuild it." >&2; exit 1; fi
cd "$(dirname "$0")" || exit 1
export HF_HOME="$D/hf" PYTHONPATH="$PWD"
if [ "${1:-app}" = "mcp" ]; then exec "$D/env/bin/python" -m hyperreal.mcp_server; fi
exec "$D/env/bin/python" -m hyperreal.cli "${@:-app}"
