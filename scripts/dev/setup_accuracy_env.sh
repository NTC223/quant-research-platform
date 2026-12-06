#!/usr/bin/env bash
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
CONDA_PY="${CONDA_PY:-$(command -v python)}"
"$CONDA_PY" -m venv --system-site-packages .venv-accuracy
.venv-accuracy/bin/pip install -q -r requirements-accuracy.txt
PY312="${PY312:-/usr/bin/python3.12}"
if [ -x "$PY312" ]; then
  "$PY312" -m venv .venv-qlib
  .venv-qlib/bin/pip install -q pyqlib==0.9.7 pyarrow
else
  echo "không có python3.12 — bỏ qua .venv-qlib (Qlib sẽ là NOT_INSTALLED)" >&2
fi
