#!/usr/bin/env bash
set -euo pipefail
root="$(cd "$(dirname "$0")/.." && pwd)"
cd "$root"
export PYTHONPATH="${root}/src${PYTHONPATH:+:$PYTHONPATH}"
PORT="${PORT:-8765}"
if python3 - "$PORT" <<'PY'
import socket
import sys

port = int(sys.argv[1])
probe = socket.socket()
probe.settimeout(0.5)
try:
    probe.connect(("127.0.0.1", port))
except OSError:
    sys.exit(1)
else:
    sys.exit(0)
finally:
    probe.close()
PY
then
  echo "paper desk already listening on ${PORT}"
  exit 0
fi
mkdir -p var
exec python3 -m cryptofirmbots serve --host 0.0.0.0 --port "$PORT"
