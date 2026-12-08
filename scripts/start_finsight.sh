#!/usr/bin/env sh
set -eu
cd "$(dirname "$0")/.."
if [ -x ".venv/bin/python" ]; then
  python=".venv/bin/python"
else
  python="python3"
fi
exec "$python" scripts/start_finsight.py "$@"
