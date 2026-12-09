# Drift quality evaluation (Phase 6)

The v0.2.0 quality evidence is explicitly scoped to synthetic/reference validation. No representative labeled operational dataset has been supplied or independently validated. Do not interpret these results as production precision, false alarm rate or predictive model accuracy.

The evaluation uses 16 ordered histogram bins, independent reference and current samples, three fixed seeds (20261209–20261211), two sample sizes (128 and 1024 per window), and 20 repetitions per family/seed/size: 600 labeled cases. Labels are assigned from the generating distribution, not from observed PSI/KS values. The five families are stable (same distribution), weak location shift, strong location shift, spread change and disjoint sparse support. Every nonstable family is labeled positive, including weak shifts that may be below the detection thresholds. Stable windows can trigger false positives due to finite sampling and zero bins.

Thresholds are fixed at PSI 0.2 and KS 0.1; no optimization or threshold selection on these cases is performed. Evaluation seeds are distinct from the existing seeded reference benchmark. Because the generator and seeds are public and fixed, this is a reproducible regression suite, not a permanently blind holdout. Future threshold tuning requires separate calibration cases, a newly reserved evaluation set and documented changes.

The actual optimized C++ CLI is evaluated, and each score and decision is compared with the Python reference. The output records every histogram, family, sample size, label, prediction and score, plus overall and stratified confusion counts, precision, recall, F1, false-positive/negative rates and 95% Wilson intervals for recall and false-positive rate. Undefined rates are null. Wilson intervals describe conditional binomial sampling uncertainty, not deployment uncertainty; the pooled result depends on the deliberately chosen mixture of families. Per-family groups with one label do not define all metrics. Neither the PSI nor the histogram KS statistic is interpreted as a calibrated significance test.

CI requires complete evaluation, native/reference agreement and detection of all disjoint-support controls; it reports rather than suppresses weak-shift misses and stable false alarms. Do not impose an overall F1 floor on this harder suite without an independent calibration study. The existing research benchmark and its quality gate remain unchanged.

Run:
```bash
g++ -O2 -std=c++17 -Wall -Wextra -Werror drift-engine/drift_engine.cpp -o /tmp/sentinel-quality
python -m unittest discover -s benchmarks -p test_drift_quality.py
python benchmarks/evaluate_drift_quality.py --binary /tmp/sentinel-quality --output drift-quality-results.json
```

Inspect the CI artifact and link measured results before closing the synthetic quality milestone. Representative real-world evaluation remains separate and requires documented data provenance, fixed binning, non-overlapping time/entity splits, independent labels, privacy review and uncertainty reporting. No real-world quality claim is made.


## Verified fixed-threshold evaluation

[PR #145](https://github.com/CoreyLeath-code/SentinelAI/pull/145) merged after all nine workflows passed. The [quality job](https://github.com/CoreyLeath-code/SentinelAI/actions/runs/48198273444/job/147943658464) measured 415 TP, 66 TN, 54 FP, 65 FN, precision 88.49%, recall 86.46%, F1 87.46%, and zero native/reference mismatches. Stable windows at 128 observations produced 54/60 false alarms; at 1024 observations, 0/60. All strong-location, spread and disjoint-support cases were detected, but the 1024-observation weak-location group missed 60/60. The fixed thresholds are not statistically calibrated.

## Sample-size-aware calibration study

The offline research harness fits two independent threshold pairs, for 128 and 1024 observations per window. For each size, 400 independent null histogram pairs are generated using four new calibration seeds. For each PSI and KS marginal score, the conservative empirical order statistic at rank ceil((n+1) * 0.975) is used. A nominal 5% joint tail budget is split across the two OR-rule components; this is a finite-sample marginal design under exchangeability, not a guarantee for arbitrary distributions, realized fitted thresholds or operational traffic.

A separate set of three new evaluation seeds produces 600 paired comparisons using five fixed distribution families. Neither the original quality evaluation seeds nor the new evaluation seeds are used for threshold fitting. Both fixed and fitted threshold predictions are evaluated on the same windows using the real native CLI, with Python parity checks. The output contains the fitted thresholds, confusion metrics, Wilson intervals, raw evaluation histograms and commit/binary identity. Weak-shift misses and false alarms are reported even if calibration performs worse; no accuracy improvement is presumed. The CI gate checks protocol completeness, native/reference agreement and disjoint-support positive controls.

These thresholds apply only to the studied synthetic null distribution, binning and equal-sized windows. Production input weights may not be counts, and unequal or unknown window sizes are outside this protocol. The study makes no changes to service defaults, native decision semantics, alert routing or deployed policies. A production policy would require independently representative data, explicit sample-count semantics, versioning, operational review and validation of other null distributions. Public seeded evaluation is reproducible, not a permanently blind holdout.


## Verified calibration results

[PR #147](https://github.com/CoreyLeath-code/SentinelAI/pull/147) merged with nine passing workflows, twenty integration jobs and five benchmark jobs. [Paired calibration evidence](https://github.com/CoreyLeath-code/SentinelAI/actions/runs/48200429239/job/147951054237), tested merge SHA `294a05931d5b6741206c046b9fcc9a3b1aa40df5`, reports 600 evaluation cases and zero native/reference discrepancies.

| Metric | Fixed | Calibrated |
| --- | ---: | ---: |
| Precision | 88.82% | 97.74% |
| Recall | 86.04% | 81.25% |
| F1 | 87.41% | 88.74% |
| False-positive rate | 43.33% | 7.50% |
| False positives | 52 | 9 |
| False negatives | 67 | 90 |

The 95% Wilson interval for calibrated FPR is 4.00–13.64%. The nominal 5% target was not achieved on the observed pooled sample. At 128 observations, stable false alarms fell from 52/60 to 3/60 but weak-shift hits fell from 53/60 to 4/60. At 1024 observations, weak-shift hits improved from 0/60 to 31/60 while stable false alarms increased from 0/60 to 6/60. No production policy is changed. Further representative calibration and cost-sensitive review would be required.
