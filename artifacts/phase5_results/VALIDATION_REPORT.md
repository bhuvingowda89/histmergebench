# Phase 5 result validation: COMPLETE

Run `phase5-final-v1` used approved freeze `8678ce75832efa46b4a8eb706b3bfa9499bf148c335ed1f57e681e34b614a134`. All five token scopes were verified, and the frozen manifest, source plan, Mac executable digest, domain unit hashes and expected IDs matched. No frozen file was changed by this packaging step.

All 3,217 units and 31,276 case/run IDs are accounted for with zero failed, unavailable or unstarted units. Primary: 26,800 complete cases and 482,400 evaluated method rows; synthetic: 3,600 cases and 64,800 method rows; temporal: 756 windows; resource: 90 runs; controlled measured-local: 30 cases and 540 method rows.

Primary paired local-minus-merge file-level risk difference: -0.110298507; 95% file-bootstrap interval [-0.11294776119403, -0.10783582089552259]. All 268 file clusters have 100 both-decided cells. The sign-flip result and its assumption are retained in PRIMARY_ANALYSIS.json; no pooled primary p-value is reported.

Temporal statuses: {'GUARD_COUNTER_RESET': 24, 'GUARD_DUPLICATE_EVENT_COVERAGE': 30, 'GUARD_INCOMPLETE_RATE_COVERAGE': 84, 'NAN': 6, 'ORACLE_UNDEFINED': 6, 'VALUE': 606}. Resource matched live-block pairs: 80/80 eligible; resource model snapshot bound checks: 1600 contained truth. The 30 local and 30 merge timed query repetitions are within-run measurements; the frozen config's local_query_repeats=10 is stale operational metadata. No population cost ranking or Phase 6 inference is made here.

The ZIP is compact. Primary, synthetic and resource unit JSON and engine server logs remain at the full output root; FILE_INDEX.json and the domain ledgers record their paths, byte sizes and SHA-256 hashes. Temporal and controlled local unit JSON, aggregate results, primary analysis and normative plan are included. No raw third-party file, TSDB store, executable or per-row latency trace is included.
