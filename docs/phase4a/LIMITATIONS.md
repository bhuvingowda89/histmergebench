# Limits and research boundaries

Phase 4A validates exact raw-request ground truth only. The Phase 3E archive is a conditional checkpoint, not approval for a final campaign. No histogram merging, PromQL, resource measurement, migration, inferential comparison or effectiveness claim is made here.

The optional exploratory parity replay is skipped because no verified local 000–011 raw files were supplied. The 012–279 reserved files and GenTD26 raw data were not opened. The source manifest inside the Phase 3E ZIP was used only as checkpoint metadata and remains unchanged. No third-party raw data are included.

`open_exploratory` requires a configured canonical trusted root and a pinned manifest entry for an explicitly allowlisted 000–011 ID. It rejects path aliases and symlinks before invoking the opener and verifies byte size and Git blob SHA-1 before returning bytes to a parser. Tests use only synthetic temporary bytes and mocked openers. This is a library boundary, not global filesystem read control. Portable path checks cannot eliminate filesystem races between checking and opening; callers must keep the trusted root under their control. SHA-1 identifies the pinned historical Git blob, not a modern adversarial authenticity guarantee.

Completeness is a producer assertion. This model can enforce declared source status and row membership but cannot independently prove upstream collection completeness. File-order cohort membership likewise depends on producer assignment. Overlapping temporal windows are rejected by the cohort-set validator in this phase. Timestamps are nonnegative exact event time relative to an explicit common origin; calendar parsing and clock synchronization are outside scope.
