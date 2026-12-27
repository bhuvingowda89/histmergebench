"""Canonical JSON and semantic fingerprints. No binary floats enter canonical data."""

from dataclasses import asdict, fields
from fractions import Fraction
import hashlib
import json

from .model import Observation, Scope, SLOContract, SourceState, ValidationError


def fraction(value: Fraction) -> dict:
    return {"numerator": value.numerator, "denominator": value.denominator}


def canonical_json(value) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def model_to_dict(value):
    """JSON-compatible canonical model form, including unordered expected sources."""
    if type(value) not in {Observation, Scope, SLOContract, SourceState}:
        raise ValidationError("unsupported model type")
    data = asdict(value)
    if type(value) is Scope and data["source_states"] is not None:
        data["source_states"] = sorted(data["source_states"], key=lambda state: state["source_id"])
    return data


def fingerprint(scope: Scope, observations: tuple[Observation, ...], contract: SLOContract) -> str:
    data = {"scope": model_to_dict(scope), "contract": model_to_dict(contract),
            "observations": sorted((model_to_dict(o) for o in observations),
                                   key=lambda o: (o["observation_id"], o["source_id"]))}
    return hashlib.sha256(canonical_json(data).encode("utf-8")).hexdigest()


def from_dict(cls, data: dict):
    if cls not in {Observation, Scope, SLOContract, SourceState} or type(data) is not dict:
        raise ValidationError("unsupported model or non-object JSON input")
    names = {f.name for f in fields(cls)}
    if set(data) != names:
        raise ValidationError(f"{cls.__name__} fields differ: missing={names-set(data)}, extra={set(data)-names}")
    if cls is Scope and data["source_states"] is not None:
        if type(data["source_states"]) is not list:
            raise ValidationError("source_states JSON must be a list or null")
        data = {**data, "source_states": tuple(from_dict(SourceState, s) for s in data["source_states"])}
    if cls is Scope and data["source_states"] is not None:
        data = {**data, "source_states": tuple(sorted(data["source_states"], key=lambda s: s.source_id))}
    return cls(**data)
