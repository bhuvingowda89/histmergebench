#!/usr/bin/env bash
# Future Phase 5 only. This file is not an approval and must not be run in Phase 4.
set -euo pipefail
if [[ $# -ne 3 ]]; then
  echo 'Usage: bash scripts/run_phase4fh_after_approval.sh RUN_ID APPROVAL_DIRECTORY OUTPUT_ROOT' >&2
  exit 2
fi
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
RUN_ID="$1"
APPROVAL_DIR="$2"
OUTPUT_ROOT="$3"
if [[ "$OUTPUT_ROOT" != /* ]]; then
  echo 'OUTPUT_ROOT must be absolute' >&2
  exit 2
fi
PYTHON="${HMB_PYTHON:-$(command -v python3.11 || true)}"
if [[ -z "$PYTHON" ]]; then
  echo 'Python 3.11 is required' >&2
  exit 2
fi
export PYTHONPATH="$ROOT/src:$ROOT"
"$PYTHON" scripts/preflight_phase5.py "$RUN_ID" "$APPROVAL_DIR" "$OUTPUT_ROOT"
PROMETHEUS="/private/tmp/hmb-prometheus-3.17.0-darwin-arm64/prometheus"
if [[ ! -x "$PROMETHEUS" ]]; then
  echo 'Pinned Prometheus executable absent; prepare and verify the 3.17.0 archive first' >&2
  exit 2
fi
VERSION_TEXT="$("$PROMETHEUS" --version 2>&1)"
if [[ "$VERSION_TEXT" != *3.17.0* || "$VERSION_TEXT" != *09044a3c117f4690a75518ae0ef591a9c7181939* ]]; then
  echo 'Prometheus version/revision mismatch' >&2
  exit 2
fi
"$PYTHON" - "$PROMETHEUS" "$ROOT/artifacts/phase4de_completion/ENVIRONMENT.json" <<'PY'
import hashlib, json, pathlib, sys
binary = pathlib.Path(sys.argv[1]).read_bytes()
expected = json.load(open(sys.argv[2]))['executables']['prometheus']['sha256']
if hashlib.sha256(binary).hexdigest() != expected:
    raise SystemExit('Prometheus executable differs from approved Mac checkpoint')
PY
"$PYTHON" scripts/run_phase5_domains.py "$RUN_ID" "$APPROVAL_DIR" "$OUTPUT_ROOT" \
  "$PROMETHEUS" "/private/tmp/hmb-fh-stores-$RUN_ID"
