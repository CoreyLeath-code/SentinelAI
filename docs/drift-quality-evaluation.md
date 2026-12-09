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
