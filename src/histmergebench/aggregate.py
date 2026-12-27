"""Lossless count coarsening for compatible snapshot families."""

from fractions import Fraction

from .histogram import Snapshot
from .model import ValidationError


class IncompatibleMerge(ValidationError):
    """A valid family/layout combination has no direct native merge result."""


def _check(snapshots) -> tuple[Snapshot, ...]:
    items = tuple(snapshots)
    if not items or any(type(s) is not Snapshot for s in items):
        raise ValidationError("merge requires nonempty snapshots")
    first = items[0]
    for item in items[1:]:
        if (item.dataset_id, item.scenario_id, item.scope_id, item.config_id) != (first.dataset_id, first.scenario_id, first.scope_id, first.config_id):
            raise ValidationError("merge snapshot identity mismatch")
    components = [source_id for item in items for source_id in item.component_sources]
    if len(components) != len(set(components)):
        raise ValidationError("source contributes more than once to merge")
    return items


def merge_custom(snapshots) -> Snapshot:
    items = _check(snapshots)
    if any(s.family != "custom" for s in items):
        raise IncompatibleMerge("MIXED_OR_NONCUSTOM_FAMILY")
    common = tuple(sorted(set.intersection(*(set(s.layout) for s in items))))
    counts = []
    previous = 0
    for edge in common:
        cumulative = sum(s.cumulative()[s.layout.index(edge)] for s in items)
        counts.append(cumulative - previous)
        previous = cumulative
    total = sum(s.n for s in items)
    counts.append(total - previous)
    total_sum = sum((s.sum_seconds for s in items), Fraction(0)) if all(s.sum_seconds is not None for s in items) else None
    first = items[0]
    return Snapshot(first.dataset_id, first.scenario_id, first.scope_id, first.config_id, "MERGED",
                    "custom", common, tuple(counts), counts[0], total, total_sum,
                    "native-common-boundaries", tuple(sorted(s for item in items for s in item.component_sources)))


def downscale(snapshot: Snapshot, schema: int) -> Snapshot:
    if type(snapshot) is not Snapshot or snapshot.family != "exponential":
        raise ValidationError("downscale requires exponential snapshot")
    if type(schema) is not int or schema not in (1, 2, 3, 4) or schema > snapshot.layout:
        raise ValidationError("target schema must be supported and no finer")
    factor = 1 << (snapshot.layout - schema)
    bins = {}
    for index, count in snapshot.counts:
        mapped = -((-index) // factor)  # integer ceil, also correct for negative indices
        bins[mapped] = bins.get(mapped, 0) + count
    return Snapshot(snapshot.dataset_id, snapshot.scenario_id, snapshot.scope_id, snapshot.config_id,
                    snapshot.source_id, "exponential", schema, tuple(sorted(bins.items())),
                    snapshot.zero_count, snapshot.n, snapshot.sum_seconds, snapshot.provenance_id, snapshot.component_sources)


def merge_exponential(snapshots) -> Snapshot:
    items = _check(snapshots)
    if any(s.family != "exponential" for s in items):
        raise IncompatibleMerge("MIXED_OR_NONEXPONENTIAL_FAMILY")
    target = min(s.layout for s in items)
    bins = {}
    for item in items:
        for index, count in downscale(item, target).counts:
            bins[index] = bins.get(index, 0) + count
    first = items[0]
    total_sum = sum((s.sum_seconds for s in items), Fraction(0)) if all(s.sum_seconds is not None for s in items) else None
    return Snapshot(first.dataset_id, first.scenario_id, first.scope_id, first.config_id, "MERGED",
                    "exponential", target, tuple(sorted(bins.items())), sum(s.zero_count for s in items),
                    sum(s.n for s in items), total_sum, "coarsest-exponential-schema",
                    tuple(sorted(s for item in items for s in item.component_sources)))


def merge_native(snapshots) -> Snapshot:
    items = _check(snapshots)
    families = {s.family for s in items}
    if families == {"custom"}:
        return merge_custom(items)
    if families == {"exponential"}:
        return merge_exponential(items)
    raise IncompatibleMerge("MIXED_CUSTOM_EXPONENTIAL_FAMILY")
