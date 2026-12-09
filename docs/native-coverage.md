# Native drift engine coverage and Phase 6 acceptance

The native coverage job compiles the real C++ drift engine with GCC coverage instrumentation and runs the existing native/HTTP contract suite against it. This is a separate build from the existing AddressSanitizer/UndefinedBehaviorSanitizer job, which continues unchanged. Coverage is calculated only from unique executable lines in drift-engine/drift_engine.cpp; header and test coverage cannot inflate the percentage. Missing or empty source evidence fails the job. CI requires at least 80% native source line coverage and uploads raw gcov JSON plus a commit-linked summary including uncovered line numbers.

This is an initial scoped gate, not proof that all critical Go and Python modules meet the roadmap's 80% goal. Broader coverage and failure-path assessment remain outstanding. No percentage is claimed until CI executes.

## Related quality evidence and open performance regression

The [PR #145 quality job](https://github.com/CoreyLeath-code/SentinelAI/actions/runs/48198273444/job/147943658464) passed on tested merge SHA df58aeb6f2b8ed6733c3e16ac7c8d13ec3c60aa3: 600 synthetic cases, 415 TP, 66 TN, 54 FP, 65 FN; precision 88.49%, recall 86.46%, F1 87.46%, zero native/reference mismatches. All strong-location, spread and sparse-support cases were detected. Stable 128-observation windows had 54/60 false alarms versus 0/60 at 1024 observations. Weak shifts at 1024 observations were missed in all 60 cases. These are important limitations, not calibrated deployment error rates. Thresholds must not be tuned on this fixed evaluation suite; a separate calibration protocol and new evaluation seeds would be needed.

The same PR's [short soak job](https://github.com/CoreyLeath-code/SentinelAI/actions/runs/48198273444/job/147943658763) accepted and persisted all 600 events but measured p95 102.53 ms against the provisional 50 ms gate. The failure is retained as evidence; the threshold is unchanged. A rerun was requested to distinguish reproducibility from transient variability; passing a rerun alone does not explain the cause. Full-duration soak and controlled-runner calibration remain open.
