"""Verify the official Darwin arm64 release and extract only executable files to /private/tmp."""

import argparse
import hashlib
import json
from pathlib import Path
import platform
import subprocess
import tarfile

EXPECTED_SHA256 = "9b104a44c145964e774e03a846a81a7021afc2647410a8d486119ca72e8523df"
URL = "https://github.com/prometheus/prometheus/releases/download/v3.17.0/prometheus-3.17.0.darwin-arm64.tar.gz"
REVISION = "09044a3c117f4690a75518ae0ef591a9c7181939"


def prepare(archive_path: Path, destination: Path):
    if platform.system() != "Darwin" or platform.machine() != "arm64":
        raise RuntimeError("this pinned executable preparation is for Darwin arm64")
    if not archive_path.is_file():
        raise FileNotFoundError(f"official archive unavailable: {archive_path}")
    digest = hashlib.sha256(archive_path.read_bytes()).hexdigest()
    if digest != EXPECTED_SHA256:
        raise RuntimeError(f"release checksum mismatch: {digest}")
    destination.mkdir(parents=True, exist_ok=True)
    executables = {}
    with tarfile.open(archive_path, "r:gz") as archive:
        for name in ("prometheus", "promtool"):
            matches = [m for m in archive.getmembers() if m.name.endswith("/" + name) and m.isfile()]
            if len(matches) != 1:
                raise RuntimeError(f"expected one regular {name} member")
            member = matches[0]
            if ".." in Path(member.name).parts or member.issym() or member.islnk():
                raise RuntimeError("unsafe executable member")
            data = archive.extractfile(member).read()
            target = destination / name
            target.write_bytes(data)
            target.chmod(0o755)
            executables[name] = {"path": str(target), "sha256": hashlib.sha256(data).hexdigest(),
                                 "bytes": len(data)}
    versions = {}
    for name in ("prometheus", "promtool"):
        result = subprocess.run([str(destination / name), "--version"], capture_output=True, text=True, timeout=10)
        versions[name] = {"exit_code": result.returncode, "stdout": result.stdout, "stderr": result.stderr}
        if result.returncode != 0 or "3.17.0" not in result.stdout + result.stderr or REVISION not in result.stdout + result.stderr:
            raise RuntimeError(f"{name} version/revision mismatch")
    return {"archive_url": URL, "archive_path": str(archive_path), "expected_sha256": EXPECTED_SHA256,
            "actual_sha256": digest, "revision": REVISION, "executables": executables, "versions": versions}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--archive", type=Path, default=Path("prometheus-3.17.0.darwin-arm64.tar.gz"))
    parser.add_argument("--destination", type=Path, default=Path("/private/tmp/hmb-prometheus-3.17.0-darwin-arm64"))
    args = parser.parse_args()
    print(json.dumps(prepare(args.archive, args.destination), sort_keys=True, indent=2))
