"""Phase 4A exact oracle; no histogram estimates."""

from .model import Observation, Scope, SLOContract, SourceState, ValidationError
from .oracle import OracleResult, evaluate, evaluate_many, evaluate_batch

__all__ = ["Observation", "Scope", "SLOContract", "SourceState", "ValidationError", "OracleResult", "evaluate", "evaluate_many", "evaluate_batch"]
