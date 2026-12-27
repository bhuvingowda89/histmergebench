"""Live Prometheus process, HTTP query adapter and explicit result states."""

from dataclasses import dataclass
from fractions import Fraction
import json
import math
from pathlib import Path
import socket
import subprocess
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from .model import SLOContract, ValidationError


@dataclass(frozen=True)
class EngineResult:
    engine_version: str
    case_id: str
    method_id: str
    query_id: str
    source_ids: tuple[str, ...]
    window_id: str | None
    threshold_seconds: Fraction
    target: Fraction
    expected_source_count: int
    returned_source_count: int | None
    http_status: int | None
    api_status: str | None
    result_type: str | None
    returned_cardinality: int | None
    warnings: tuple[str, ...]
    infos: tuple[str, ...]
    value: float | None
    status: str
    reason: str
    raw_response: str | None
    point_decision: str
    near_target: bool

    def to_dict(self):
        def rat(v):
            return {"numerator": v.numerator, "denominator": v.denominator}
        return {**self.__dict__, "threshold_seconds": rat(self.threshold_seconds), "target": rat(self.target),
                "source_ids": list(self.source_ids), "warnings": list(self.warnings), "infos": list(self.infos)}


def parse_query_response(raw: bytes | None, http_status: int | None, *, engine_version: str,
                         case_id: str, method_id: str, query_id: str, source_ids: tuple[str, ...],
                         contract: SLOContract, returned_source_ids: tuple[str, ...] | None = None,
                         window_id: str | None = None, transport_reason: str | None = None,
                         is_fraction: bool = True) -> EngineResult:
    """Parse one expected scalar/vector result; completeness is from a separate coverage query."""
    expected = len(source_ids)
    base = dict(engine_version=engine_version, case_id=case_id, method_id=method_id, query_id=query_id,
                source_ids=source_ids, window_id=window_id, threshold_seconds=contract.threshold_seconds,
                target=contract.target, expected_source_count=expected,
                returned_source_count=None if returned_source_ids is None else len(returned_source_ids),
                http_status=http_status, api_status=None, result_type=None, returned_cardinality=None,
                warnings=(), infos=(), value=None, status="UNAVAILABLE", reason="UNKNOWN",
                raw_response=None if raw is None else raw.decode("utf-8", errors="replace"),
                point_decision="UNAVAILABLE", near_target=False)
    if transport_reason is not None:
        base.update(status="TIMEOUT" if transport_reason == "TIMEOUT" else "ERROR", reason=transport_reason)
        return EngineResult(**base)
    if raw is None:
        base.update(status="ERROR", reason="NO_HTTP_BODY")
        return EngineResult(**base)
    try:
        body = json.loads(raw)
    except (ValueError, UnicodeDecodeError):
        base.update(status="ERROR", reason="MALFORMED_JSON")
        return EngineResult(**base)
    if type(body) is not dict:
        base.update(status="ERROR", reason="MALFORMED_API_OBJECT")
        return EngineResult(**base)
    warnings = body.get("warnings", [])
    infos = body.get("infos", [])
    if type(warnings) is not list or type(infos) is not list or any(type(x) is not str for x in warnings + infos):
        base.update(status="ERROR", reason="MALFORMED_ANNOTATIONS")
        return EngineResult(**base)
    base.update(api_status=body.get("status"), warnings=tuple(warnings), infos=tuple(infos))
    if http_status != 200 or body.get("status") != "success":
        base.update(status="ERROR", reason=body.get("errorType", "API_ERROR"))
        return EngineResult(**base)
    data = body.get("data")
    if type(data) is not dict or data.get("resultType") not in {"vector", "scalar"}:
        base.update(status="ERROR", reason="UNSUPPORTED_RESULT_TYPE")
        return EngineResult(**base)
    result_type = data["resultType"]
    result = data.get("result")
    if result_type == "vector":
        if type(result) is not list:
            base.update(status="ERROR", reason="MALFORMED_VECTOR")
            return EngineResult(**base)
        cardinality = len(result)
        base.update(result_type=result_type, returned_cardinality=cardinality)
        if cardinality == 0:
            base.update(status="NO_SERIES", reason="EMPTY_VECTOR")
            return EngineResult(**base)
        if cardinality != 1:
            base.update(status="MULTI_SERIES", reason="EXPECTED_ONE_SERIES")
            return EngineResult(**base)
        item = result[0]
        value_pair = item.get("value") if type(item) is dict else None
    else:
        base.update(result_type=result_type, returned_cardinality=1)
        value_pair = result
    if type(value_pair) is not list or len(value_pair) != 2 or type(value_pair[1]) is not str:
        base.update(status="ERROR", reason="MALFORMED_SAMPLE")
        return EngineResult(**base)
    try:
        value = float(value_pair[1])
    except ValueError:
        base.update(status="ERROR", reason="MALFORMED_NUMBER")
        return EngineResult(**base)
    if math.isnan(value):
        base.update(status="NAN", reason="ENGINE_NAN")
        return EngineResult(**base)
    if math.isinf(value):
        base.update(status="INF", reason="ENGINE_INF")
        return EngineResult(**base)
    if returned_source_ids is None and expected > 0:
        base.update(status="INCOMPLETE_COVERAGE", reason="COVERAGE_NOT_CHECKED")
        return EngineResult(**base)
    if returned_source_ids is not None and tuple(sorted(returned_source_ids)) != tuple(sorted(source_ids)):
        base.update(status="INCOMPLETE_COVERAGE", reason="SOURCE_SET_MISMATCH")
        return EngineResult(**base)
    decision = ("PASS" if value >= float(contract.target) else "BREACH") if is_fraction else "NOT_APPLICABLE"
    base.update(value=value, status="VALUE", reason="COMPLETE", point_decision=decision,
                near_target=is_fraction and abs(value - float(contract.target)) <= 1e-10)
    return EngineResult(**base)


def http_request(base: str, path: str, data: bytes | None = None, headers=None, timeout=10):
    request = Request(base + path, data=data, headers=headers or {})
    try:
        with urlopen(request, timeout=timeout) as response:
            return response.status, dict(response.headers), response.read()
    except HTTPError as exc:
        return exc.code, dict(exc.headers), exc.read()


def query(base: str, expression: str, timestamp_seconds: float, timeout=10):
    path = "/api/v1/query?" + urlencode({"query": expression, "time": timestamp_seconds})
    return http_request(base, path, timeout=timeout)


def coverage_from_response(raw: bytes, expected_source_ids: tuple[str, ...], source_label="src") -> dict:
    """Keep planned membership separate from the scalar aggregate query."""
    try:
        body = json.loads(raw)
        if body.get("status") != "success" or body["data"]["resultType"] != "vector":
            raise ValueError("coverage query did not return a successful vector")
        vector = body["data"]["result"]
        observed = [item["metric"][source_label] for item in vector]
        values = {item["metric"][source_label]: item["value"][1] for item in vector}
    except (ValueError, TypeError, KeyError) as exc:
        raise ValidationError("malformed coverage response") from exc
    if len(observed) != len(set(observed)):
        reason = "DUPLICATE_SOURCE_LABEL"
    elif set(observed) - set(expected_source_ids):
        reason = "UNKNOWN_SOURCE_LABEL"
    elif set(observed) != set(expected_source_ids):
        reason = "MISSING_SOURCE_LABEL"
    else:
        reason = "COMPLETE"
    return {"expected_source_ids": list(expected_source_ids), "returned_source_ids": sorted(observed),
            "expected_source_count": len(expected_source_ids), "returned_source_count": len(observed),
            "cardinality": len(vector), "reason": reason,
            "source_values": values,
            "warnings": body.get("warnings", []), "infos": body.get("infos", []),
            "raw_response": raw.decode("utf-8", errors="replace")}


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class PrometheusServer:
    def __init__(self, executable: Path, root: Path, extra_flags=()):
        self.executable = Path(executable)
        self.root = Path(root)
        self.extra_flags = tuple(extra_flags)
        self.process = None
        self.log_handle = None
        self.port = None

    def __enter__(self):
        if not self.executable.is_file():
            raise ValidationError("verified Prometheus executable is required")
        self.root.mkdir(parents=True, exist_ok=False)
        (self.root / "prometheus.yml").write_text("global:\n  scrape_interval: 15s\nscrape_configs: []\n")
        self.port = free_port()
        self.log_handle = (self.root / "server.log").open("wb")
        args = [str(self.executable), f"--config.file={self.root / 'prometheus.yml'}",
                f"--storage.tsdb.path={self.root / 'tsdb'}", f"--web.listen-address=127.0.0.1:{self.port}",
                "--web.enable-remote-write-receiver", "--web.enable-admin-api", *self.extra_flags]
        self.args = args
        self.process = subprocess.Popen(args, stdout=self.log_handle, stderr=subprocess.STDOUT)
        self.base = f"http://127.0.0.1:{self.port}"
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            if self.process.poll() is not None:
                self.__exit__(None, None, None)
                raise ValidationError("Prometheus exited before readiness")
            try:
                status, _, _ = http_request(self.base, "/-/ready", timeout=1)
                if status == 200:
                    return self
            except (URLError, TimeoutError):
                pass
            time.sleep(.1)
        self.__exit__(None, None, None)
        raise ValidationError("Prometheus readiness timeout")

    def __exit__(self, *_):
        if self.process is not None and self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait(timeout=5)
        if self.log_handle is not None:
            self.log_handle.close()

    def write_v2(self, compressed: bytes, expected_histograms: int, expected_samples: int):
        headers = {"Content-Encoding": "snappy",
                   "Content-Type": "application/x-protobuf;proto=io.prometheus.write.v2.Request",
                   "X-Prometheus-Remote-Write-Version": "2.0.0"}
        status, response_headers, body = http_request(self.base, "/api/v1/write", compressed, headers, timeout=15)
        lowered = {key.lower(): value for key, value in response_headers.items()}
        accepted_hist = lowered.get("x-prometheus-remote-write-histograms-written")
        accepted_samples = lowered.get("x-prometheus-remote-write-samples-written")
        if status != 204 or accepted_hist is None or accepted_samples is None:
            raise ValidationError(f"RW2 acceptance/header failure: status={status}, hist={accepted_hist}, samples={accepted_samples}, body={body[:200]!r}")
        if int(accepted_hist) != expected_histograms or int(accepted_samples) != expected_samples:
            raise ValidationError("RW2 accepted count differs from planned count")
        return {"http_status": status, "headers": response_headers,
                "accepted_histograms": int(accepted_hist), "accepted_samples": int(accepted_samples)}
