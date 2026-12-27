"""Minimal Remote Write 2.0 protobuf/Snappy encoder for bounded synthetic fixtures.

Field numbers follow Prometheus v3.17.0 prompb/io/prometheus/write/v2/types.proto.
No generated protobuf package is required. Only the used message subset is emitted.
"""

from ctypes import CDLL, byref, c_size_t, create_string_buffer
from dataclasses import dataclass
from fractions import Fraction
import ctypes.util
import math
import struct

from .histogram import Snapshot
from .model import ValidationError


def varint(value: int) -> bytes:
    if type(value) is not int or value < 0:
        raise ValidationError("protobuf varint must be nonnegative integer")
    out = bytearray()
    while value > 127:
        out.append((value & 127) | 128)
        value >>= 7
    out.append(value)
    return bytes(out)


def zigzag(value: int) -> int:
    return value * 2 if value >= 0 else -2 * value - 1


def field_varint(number: int, value: int) -> bytes:
    return varint(number << 3) + varint(value)


def field_bytes(number: int, value: bytes) -> bytes:
    return varint((number << 3) | 2) + varint(len(value)) + value


def field_double(number: int, value: float) -> bytes:
    if not math.isfinite(value):
        raise ValidationError("nonfinite protobuf double")
    return varint((number << 3) | 1) + struct.pack("<d", value)


def packed_varints(number: int, values) -> bytes:
    payload = b"".join(varint(value) for value in values)
    return field_bytes(number, payload) if payload else b""


def packed_doubles(number: int, values) -> bytes:
    payload = b"".join(struct.pack("<d", float(value)) for value in values)
    if any(not math.isfinite(float(value)) for value in values):
        raise ValidationError("nonfinite packed double")
    return field_bytes(number, payload) if payload else b""


def snappy_block(data: bytes) -> bytes:
    """Use the installed native Snappy block API, not Snappy framing."""
    library_name = ctypes.util.find_library("snappy")
    if library_name is None:
        raise ValidationError("native libsnappy is unavailable")
    lib = CDLL(library_name)
    lib.snappy_max_compressed_length.argtypes = [c_size_t]
    lib.snappy_max_compressed_length.restype = c_size_t
    lib.snappy_compress.argtypes = [ctypes.c_void_p, c_size_t, ctypes.c_void_p, ctypes.POINTER(c_size_t)]
    lib.snappy_compress.restype = ctypes.c_int
    capacity = c_size_t(lib.snappy_max_compressed_length(len(data)))
    output = create_string_buffer(capacity.value)
    if lib.snappy_compress(data, len(data), output, byref(capacity)) != 0:
        raise ValidationError("Snappy compression failed")
    return output.raw[:capacity.value]


def histogram_message(snapshot: Snapshot, timestamp_ms: int, start_timestamp_ms: int | None = None) -> bytes:
    if type(snapshot) is not Snapshot or type(timestamp_ms) is not int:
        raise ValidationError("histogram write requires snapshot and millisecond timestamp")
    if snapshot.sum_seconds is None:
        raise ValidationError("remote-write histogram requires a recorded exact sum")
    schema = -53 if snapshot.family == "custom" else snapshot.layout
    message = field_varint(1, snapshot.n) + field_double(3, float(snapshot.sum_seconds))
    message += field_varint(4, zigzag(schema))
    if snapshot.family == "custom":
        if snapshot.zero_count != snapshot.counts[0]:
            raise ValidationError("custom zero count mismatch")
        counts = snapshot.counts
        offset = 0
        message += packed_doubles(16, snapshot.layout)
    else:
        message += field_varint(6, snapshot.zero_count)
        if snapshot.counts:
            offset = snapshot.counts[0][0]
            last = snapshot.counts[-1][0]
            observed = dict(snapshot.counts)
            counts = tuple(observed.get(i, 0) for i in range(offset, last + 1))
        else:
            offset, counts = 0, ()
    if counts:
        span = field_varint(1, zigzag(offset)) + field_varint(2, len(counts))
        message += field_bytes(11, span)
        previous = 0
        deltas = []
        for count in counts:
            deltas.append(zigzag(count - previous))
            previous = count
        message += packed_varints(12, deltas)
    message += field_varint(15, timestamp_ms)
    if start_timestamp_ms is not None:
        if type(start_timestamp_ms) is not int or start_timestamp_ms <= 0 or start_timestamp_ms > timestamp_ms:
            raise ValidationError("invalid histogram start timestamp")
        message += field_varint(17, start_timestamp_ms)
    return message


@dataclass(frozen=True)
class SyntheticFixtureHistogram:
    """Explicit schema-0/-53 migration fixture, separate from the 4BC snapshot model."""

    schema: int
    count: int
    sum_seconds: float
    positive_offset: int
    positive_counts: tuple[int, ...]
    custom_values: tuple[float, ...] = ()
    zero_count: int = 0

    def __post_init__(self):
        if self.schema not in (-53, 0) or type(self.count) is not int or self.count < 0:
            raise ValidationError("invalid synthetic migration schema/count")
        if not math.isfinite(self.sum_seconds) or self.sum_seconds < 0:
            raise ValidationError("invalid synthetic migration sum")
        if type(self.positive_counts) is not tuple or any(type(c) is not int or c < 0 for c in self.positive_counts):
            raise ValidationError("invalid synthetic migration bucket counts")
        if type(self.zero_count) is not int or self.zero_count < 0 or sum(self.positive_counts) + self.zero_count != self.count:
            raise ValidationError("synthetic migration count conservation failed")
        if self.schema == -53 and (len(self.positive_counts) != len(self.custom_values) + 1 or
                                   self.positive_offset != 0 or self.zero_count != 0):
            raise ValidationError("invalid custom migration fixture")
        if self.schema == 0 and self.custom_values:
            raise ValidationError("exponential migration fixture has custom values")


def fixture_histogram_message(fixture: SyntheticFixtureHistogram, timestamp_ms: int, start_timestamp_ms=None) -> bytes:
    message = field_varint(1, fixture.count) + field_double(3, fixture.sum_seconds)
    message += field_varint(4, zigzag(fixture.schema))
    if fixture.schema == -53:
        message += packed_doubles(16, fixture.custom_values)
    else:
        message += field_varint(6, fixture.zero_count)
    if fixture.positive_counts:
        message += field_bytes(11, field_varint(1, zigzag(fixture.positive_offset)) + field_varint(2, len(fixture.positive_counts)))
        previous = 0
        deltas = []
        for count in fixture.positive_counts:
            deltas.append(zigzag(count - previous))
            previous = count
        message += packed_varints(12, deltas)
    message += field_varint(15, timestamp_ms)
    if start_timestamp_ms is not None:
        message += field_varint(17, start_timestamp_ms)
    return message


@dataclass(frozen=True)
class Series:
    labels: tuple[tuple[str, str], ...]
    samples: tuple[tuple[int, float], ...] = ()
    histograms: tuple[tuple[int, Snapshot | SyntheticFixtureHistogram], ...] = ()
    metric_type: int = 1  # counter=1, histogram=3
    start_timestamp_ms: int | None = None

    def __post_init__(self):
        if not self.labels or tuple(sorted(self.labels)) != self.labels or len({k for k, _ in self.labels}) != len(self.labels):
            raise ValidationError("series labels must be unique and sorted")
        if self.samples and self.histograms or not self.samples and not self.histograms:
            raise ValidationError("series must have samples or histograms, not both")
        if self.metric_type not in (1, 3):
            raise ValidationError("unsupported metadata metric type")
        times = [t for t, _ in (self.samples or self.histograms)]
        if times != sorted(set(times)):
            raise ValidationError("series timestamps must increase")


def request_v2(series: tuple[Series, ...]) -> bytes:
    if type(series) is not tuple or not series or any(type(s) is not Series for s in series):
        raise ValidationError("remote-write request needs Series tuple")
    symbols = [""]
    for item in series:
        for name, value in item.labels:
            for symbol in (name, value):
                if symbol not in symbols:
                    symbols.append(symbol)
    refs = {symbol: i for i, symbol in enumerate(symbols)}
    output = b"".join(field_bytes(4, symbol.encode()) for symbol in symbols)
    for item in series:
        payload = packed_varints(1, (refs[x] for pair in item.labels for x in pair))
        for timestamp_ms, value in item.samples:
            sample = field_double(1, value) + field_varint(2, timestamp_ms)
            if item.start_timestamp_ms is not None:
                sample += field_varint(3, item.start_timestamp_ms)
            payload += field_bytes(2, sample)
        for timestamp_ms, snapshot in item.histograms:
            encoded = (histogram_message(snapshot, timestamp_ms, item.start_timestamp_ms)
                       if type(snapshot) is Snapshot else fixture_histogram_message(snapshot, timestamp_ms, item.start_timestamp_ms))
            payload += field_bytes(3, encoded)
        payload += field_bytes(5, field_varint(1, item.metric_type))
        output += field_bytes(5, payload)
    return output


def labels(**values):
    return tuple(sorted(values.items()))
