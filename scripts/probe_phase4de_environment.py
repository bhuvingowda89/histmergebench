"""Record actual binary/download/loopback prerequisites without starting Prometheus."""

import json
from pathlib import Path
import socket
import subprocess

ROOT = Path(__file__).resolve().parents[1]
URL = "https://github.com/prometheus/prometheus/releases/download/v3.17.0/prometheus-3.17.0.darwin-arm64.tar.gz"


def probe():
    archive = ROOT / "prometheus-3.17.0.darwin-arm64.tar.gz"
    curl = subprocess.run(["curl", "-fIL", "--connect-timeout", "5", "--max-time", "10", URL],
                          capture_output=True, text=True)
    with socket.socket() as sock:
        try:
            sock.bind(("127.0.0.1", 0))
            loopback = {"status": "AVAILABLE", "port": sock.getsockname()[1]}
        except OSError as exc:
            loopback = {"status": "BLOCKED", "errno": exc.errno,
                        "exception": type(exc).__name__, "message": str(exc)}
    return {"archive_present": archive.is_file(), "archive_name": archive.name,
            "curl_command": ["curl", "-fIL", "--connect-timeout", "5", "--max-time", "10", URL],
            "curl_exit_code": curl.returncode, "curl_stdout": curl.stdout,
            "curl_stderr": curl.stderr, "loopback_bind": loopback}


if __name__ == "__main__":
    print(json.dumps(probe(), sort_keys=True, indent=2))
