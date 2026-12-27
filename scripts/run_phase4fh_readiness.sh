#!/usr/bin/env bash
# Bounded, synthetic/metadata-only readiness workflow. No final execution.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
PYTHON="${HMB_PYTHON:-$(command -v python3.11 || true)}"
if [[ -z "$PYTHON" ]]; then
  echo 'Python 3.11+ is required' >&2
  exit 2
fi
export PYTHONPATH="$ROOT/src:$ROOT"
mkdir -p artifacts/phase4fh
"$PYTHON" scripts/phase4fh.py plan > artifacts/phase4fh/PLAN_LOG.txt 2>&1
"$PYTHON" scripts/phase4fh.py validate --plan-only > artifacts/phase4fh/VALIDATE_LOG.txt 2>&1
"$PYTHON" scripts/phase4fh.py dry-run > artifacts/phase4fh/DRY_RUN_LOG.txt 2>&1
"$PYTHON" -m unittest discover -s tests -v > artifacts/phase4fh/TEST_LOG.txt 2>&1
"$PYTHON" scripts/package_phase4fh.py
"$PYTHON" scripts/phase4fh.py validate
