# Phase 6 findings — HistMergeBench Paper 13

This is analysis of the frozen `phase5-final-v1` benchmark, not a manuscript or a new method. All 3,343 indexed Phase 5 files, 3,217 unit receipts/ledgers and 31,276 planned case/run IDs passed the audit. The audit validates stored aggregate outputs; it does not reconstruct third-party raw requests.

## RQ1–RQ2: fixed histogram decisions

The preregistered Train-Ticket file-level local-minus-merge risk difference is -11.0299 pp (95% percentile file bootstrap -11.2948 to -10.7836 pp). Local was wrong in 3665/26,800 both-decided cells; merge in 6621/26,800. The net reduction is 2956 decisions; PRIMARY_JOINT.csv distinguishes gross discordance and both-wrong cells. The sign-flip Monte Carlo p is 0.00009999, with resolution 1/10,001, conditional on exchangeable file-effect signs under the sharp symmetric null. All 268 file effects are negative, and the predeclared practical threshold is 5 pp. Files, cohorts and contracts can be dependent; the 26,800 cells are not independent replicates.

False breaches: local 3663 and merge 6621 among 12516 true-PASS paired cells. Missed breaches: local 2 and merge 0 among 14284 true-BREACH cells. Gross discordance comprises 2958 true-PASS cells where only local was correct and 2 true-BREACH cells where only merge was correct; 3663 true-PASS cells were wrong under both. The two local missed-breach case IDs and their exact truth, points and bounds are in PRIMARY_MISSED_BREACH_CASES.json. Four predeclared secondary contrasts are descriptive; no secondary p-values were computed. Method and cutoff comparisons retain unsupported and indeterminate outcomes; counter_200ms is meaningful only at 200 ms, and mixed custom/exp merge is unavailable.

## RQ1–RQ2: controlled mechanism and measured-local stress test

The factorial covers 36 cells with ten declared seeds each. SYNTHETIC_SEED_EFFECTS.csv and factor/cell summaries show matched local-minus-merge effects without pooling reused seed IDs as independent factor-cell observations. Heterogeneous custom factor-level mean decision effects span 0.00 to 0.00 pp, so the primary decision pattern does not recur in these controlled cells. Its point MAE local-minus-merge factor means span -8.23 to -1.71 compliance pp. In the three controlled measured-local realizations, hetero custom local and merge each have 6 and 6 wrong decisions, respectively, among 30 contracts. This lack of a custom-order benefit in the local stress test limits external-validity claims. All uniform exponential and mixed exponential local/merge point decisions were correct in these 30 contracts; the 200 ms counter and mixed custom/exp merge were unsupported throughout. The fixed classic uses interpolation except at the 10 ms edge. These controlled outcomes are not evidence for an external production fleet.

## RQ4: migration windows and rate coverage

Among 756 planned windows, 606 local rates were VALUE; 138 were guarded. False-breach VALUE windows by scenario: [('custom_removed_boundary', 36), ('exp_downscale_rollout', 22), ('exp_upscale_after', 17)]. Exactly 498 windows have an eligible local/merge-first rate comparison; exclusions remain explicit. Guards mark unavailable decisions, not errors proved prevented. Raw truth uses [start,end), PromQL samples (end-W,end], with rate extrapolation. Overlapping lookbacks are correlated; cumulative snapshots are separate diagnostics.

## RQ3: matched resource tradeoffs

All 90 runs passed; 80/80 arm-vs-classic live-block pairs matched coverage, and 1600 cumulative count-bound checks contained exact truth. RESOURCE_PAIR_TRADEOFFS.csv preserves each seed/workload pair, and RESOURCE_RUNS.csv separates Snappy wire bytes, logical snapshot bytes, matched live blocks, RSS, CPU and query timing. The 30 timed queries per comparable order are within-run repetitions. Five matched seeds per workload support descriptive tradeoffs, not a population cost ranking, throughput claim or cache-cold first-query claim. Occupied bins were not recorded by the live resource run.

## Scope and threats

Train-Ticket source splitting is synthetic and cohorts follow file order, not observed outage time. Cutoffs, layouts and synthetic distributions were fixed. Model bounds and live engine rates have different semantics. Temporal guards trade availability for decision eligibility; windows overlap. The resource work used five matched seeds per workload, and the measured-local service has only three controlled realizations on one Mac. Literature and novelty positioning belongs to Phase 7.
