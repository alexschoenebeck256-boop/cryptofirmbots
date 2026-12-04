#!/usr/bin/env bash
set -euo pipefail
root="$(cd "$(dirname "$0")/.." && pwd)"
cd "$root"
export PYTHONPATH="${root}/src${PYTHONPATH:+:$PYTHONPATH}"
python3 -m compileall -q src tests
python3 -c "import cryptofirmbots; print(cryptofirmbots.__version__)"
