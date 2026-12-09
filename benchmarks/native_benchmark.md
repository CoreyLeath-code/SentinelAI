# Native C++ CLI benchmark (Phase 6)

Run on Linux with Python 3.11 and g++:

```bash
g++ -O2 -std=c++17 -Wall -Wextra -Werror drift-engine/drift_engine.cpp -o /tmp/sentinel-drift
python benchmarks/run_native_benchmark.py --binary /tmp/sentinel-drift --iterations 200 --output native-benchmark-results.json
```

Six closed-loop scenarios cross 32 and 4096 bins with 1, 4 and 16 concurrent subprocesses. The seed fixes the synthetic input cases, half identical and half disjoint zero-bin shifts. Ten warm-up calls per scenario are excluded. Each timed invocation includes process creation, JSON I/O, computation and output validation; queuing before thread execution is excluded. The throughput denominator includes the entire concurrent scenario. Failures are counted separately, fail the command and are not folded into successful latency percentiles. Report p50/p95/p99, successful operations/s, counts, elapsed time, aggregate child CPU time, and cumulative child peak RSS (not total simultaneous memory). Record OS, architecture, logical CPU count, Python, commit and binary hash. Use comparable hardware and compiler flags for regression comparisons. The hosted CI runner is variable and does not establish a strict latency SLO.

This is initial native CLI concurrency/load evidence, not pure algorithm timing, HTTP throughput, production stress capacity or a representative model-quality evaluation. No measured figures are asserted until the raw artifact is inspected. Follow-on work: authenticated HTTP and persisted warehouse workloads, open-loop arrival rates, overload behavior and recovery, a 30-minute soak, service CPU/RSS, and versioned baselines. The proposed Phase 6 targets remain unmeasured.
