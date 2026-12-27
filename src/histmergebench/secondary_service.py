"""Study-owned CPU plus SQLite request workload; no synthetic sleep or copied latency."""

from hashlib import pbkdf2_hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import sqlite3
import tempfile
import time
from urllib.parse import parse_qs, urlparse

from .model import ValidationError

READ_ITERATIONS = 60000
TRANSACTION_ITERATIONS = 120000
REQUEST_KINDS = ("cpu_sqlite_read", "cpu_sqlite_transaction")


class LocalWorkload:
    def __init__(self, db_path: Path):
        self.db_path = db_path
        with sqlite3.connect(str(db_path)) as db:
            db.execute("CREATE TABLE IF NOT EXISTS items (id INTEGER PRIMARY KEY, value INTEGER NOT NULL)")
            db.executemany("INSERT OR IGNORE INTO items VALUES (?, ?)", ((i, i * 13 + 7) for i in range(100)))
            db.commit()

    def request(self, request_id: str, kind: str):
        if not request_id or kind not in REQUEST_KINDS:
            raise ValidationError("invalid local request identity or kind")
        start = time.perf_counter_ns()
        key = int.from_bytes(pbkdf2_hmac("sha256", request_id.encode(), b"phase4fh-local-service",
                                         READ_ITERATIONS if kind == "cpu_sqlite_read" else TRANSACTION_ITERATIONS), "big")
        row_id = key % 100
        with sqlite3.connect(str(self.db_path), timeout=5) as db:
            value, = db.execute("SELECT value FROM items WHERE id=?", (row_id,)).fetchone()
            if kind == "cpu_sqlite_transaction":
                db.execute("UPDATE items SET value=? WHERE id=?", (value + 1, row_id))
                db.commit()
        elapsed_ns = time.perf_counter_ns() - start
        return {"request_id": request_id, "kind": kind, "server_elapsed_ns": elapsed_ns,
                "response_checksum": (value ^ key) & 0xFFFFFFFF}


def calibration(output: Path, count=12, seed=950001):
    """Disjoint tiny local-core DEV calibration; not a final loopback trace."""
    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="hmb-secondary-dev-") as directory:
        workload = LocalWorkload(Path(directory) / "dev.sqlite")
        measurements = [workload.request(f"dev-calibration-{seed}-{i}", REQUEST_KINDS[i % 2]) for i in range(count)]
    milliseconds = [x["server_elapsed_ns"] / 1e6 for x in measurements]
    return {"status": "DEV_CORE_ONLY", "dev_seed": seed, "requests": count, "kinds": list(REQUEST_KINDS),
            "min_ms": min(milliseconds), "median_ms": sorted(milliseconds)[len(milliseconds)//2],
            "max_ms": max(milliseconds), "fixed_final_threshold_ms": [10, 20, 40, 80, 160],
            "read_iterations": READ_ITERATIONS, "transaction_iterations": TRANSACTION_ITERATIONS,
            "clock": "time.perf_counter_ns", "note": "Final latency will be measured client-side over localhost only after approval."}


def serve(db_path: Path, host="127.0.0.1", port=0):
    workload = LocalWorkload(db_path)

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            parsed = urlparse(self.path)
            fields = parse_qs(parsed.query)
            if parsed.path != "/request" or len(fields.get("id", [])) != 1 or len(fields.get("kind", [])) != 1:
                self.send_error(400)
                return
            try:
                result = workload.request(fields["id"][0], fields["kind"][0])
            except ValidationError:
                self.send_error(400)
                return
            payload = json.dumps(result, sort_keys=True).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, format, *args):
            pass

    return ThreadingHTTPServer((host, port), Handler)
