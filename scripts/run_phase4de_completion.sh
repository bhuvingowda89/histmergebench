#!/usr/bin/env bash
# Run once from a normal Apple Silicon Mac Terminal with localhost access.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
PYTHON="${HMB_PYTHON:-$(command -v python3.11 || true)}"
if [[ -z "$PYTHON" ]]; then
  echo 'Python 3.11+ is required; set HMB_PYTHON to its absolute path.' >&2
  exit 2
fi
if [[ "$(uname -s)" != Darwin || "$(uname -m)" != arm64 ]]; then
  echo 'This script pins the Darwin arm64 release. Use the matching official archive/checksum for another Mac architecture.' >&2
  exit 2
fi
OUT="$ROOT/artifacts/phase4de_completion"
ARCHIVE="$ROOT/prometheus-3.17.0.darwin-arm64.tar.gz"
BIN_DIR="/private/tmp/hmb-prometheus-3.17.0-darwin-arm64"
if [[ -e "$OUT/ENVIRONMENT.json" ]]; then
  echo "Existing completion outputs found at $OUT; preserve them and review before another run." >&2
  exit 2
fi
mkdir -p "$OUT" "$OUT/engine" "$OUT/differential" "$OUT/migration" "$OUT/resources"
export PYTHONPATH="$ROOT/src:$ROOT"
"$PYTHON" - <<'PY'
import platform, socket, sys
assert sys.version_info >= (3, 11)
assert platform.system() == 'Darwin' and platform.machine() == 'arm64'
import psutil
from histmergebench.remote_write import snappy_block
assert snappy_block(b'preflight')
with socket.socket() as sock:
    sock.bind(('127.0.0.1', 0))
print('Python, psutil, native Snappy and localhost bind preflight passed')
PY
if [[ ! -f "$ARCHIVE" ]]; then
  curl -fL --retry 2 -o "$ARCHIVE" \
    https://github.com/prometheus/prometheus/releases/download/v3.17.0/prometheus-3.17.0.darwin-arm64.tar.gz
fi
ACTUAL_SHA="$(shasum -a 256 "$ARCHIVE" | awk '{print $1}')"
if [[ "$ACTUAL_SHA" != 9b104a44c145964e774e03a846a81a7021afc2647410a8d486119ca72e8523df ]]; then
  echo "Prometheus archive checksum mismatch: $ACTUAL_SHA" >&2
  exit 2
fi
"$PYTHON" scripts/prepare_phase4de_binary.py --archive "$ARCHIVE" --destination "$BIN_DIR" > "$OUT/ENVIRONMENT.json"
PROMETHEUS="$BIN_DIR/prometheus"
PROMTOOL="$BIN_DIR/promtool"
STORES="$(mktemp -d /private/tmp/hmb-phase4de-completion.XXXXXX)"
"$PYTHON" - "$STORES" "$OUT" <<'PY'
import ctypes.util, json, pathlib, platform, sys
import psutil
(pathlib.Path(sys.argv[2]) / 'RUN_CONFIG.json').write_text(json.dumps({
    'stores': sys.argv[1], 'resource_repetitions': 3, 'resource_arms': 9,
    'run_scope': 'bounded synthetic Mac smoke; no reserved raw data'}, indent=2, sort_keys=True) + '\n')
env_path = pathlib.Path(sys.argv[2]) / 'ENVIRONMENT.json'
environment = json.loads(env_path.read_text())
environment.update({'platform': platform.platform(), 'machine': platform.machine(),
                    'python': sys.version, 'psutil': psutil.__version__,
                    'libsnappy': ctypes.util.find_library('snappy'),
                    'ram_bytes': psutil.virtual_memory().total, 'cpu_count': psutil.cpu_count(),
                    'resource_store_root': sys.argv[1],
                    'shell_entrypoint': 'bash scripts/run_phase4de_completion.sh'})
env_path.write_text(json.dumps(environment, indent=2, sort_keys=True) + '\n')
PY
run_stage() {
  local name="$1"
  shift
  echo "Running $name"
  if "$@" > "$OUT/$name.log" 2>&1; then
    echo "PASS $name"
  else
    local rc=$?
    echo "FAIL $name (exit $rc); evidence preserved under $OUT" >&2
    tail -30 "$OUT/$name.log" >&2
    exit "$rc"
  fi
}
run_stage tests "$PYTHON" -m unittest discover -s tests -v
cp "$OUT/tests.log" "$OUT/TEST_LOG.txt"
run_stage engine "$PYTHON" scripts/run_phase4de_engine.py --prometheus "$PROMETHEUS" --promtool "$PROMTOOL" --output "$OUT/engine"
run_stage differential "$PYTHON" scripts/run_phase4de_differential.py --prometheus "$PROMETHEUS" --output "$OUT/differential"
run_stage migration "$PYTHON" scripts/run_phase4de_migration.py --prometheus "$PROMETHEUS" --output "$OUT/migration"
run_stage resources "$PYTHON" scripts/run_phase4de_resources.py --prometheus "$PROMETHEUS" --stores "$STORES" --output "$OUT/resources"
run_stage finalize "$PYTHON" scripts/finalize_phase4de_completion.py
echo "Review archive: $ROOT/HistMergeBench_Phase4DE_Completed_Review.zip"
echo "Validation report: $OUT/VALIDATION_REPORT.md"
