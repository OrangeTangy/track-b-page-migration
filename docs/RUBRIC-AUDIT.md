# Rubric audit

This maps every Track B requirement and rubric category to the evidence that addresses it. Point values are the rubric's category weights (200 in total), not predicted scores. Section numbers refer to [report/report.md](../report/report.md).

## Mandatory Track B requirements

| # | Requirement | Evidence |
|---|---|---|
| 1 | Proposal: problem, motivation, baseline, expected contribution, scope, risks, planned metrics | Report §1, one bullet for each |
| 2 | Related work, with the gap stated | Report §2: AutoNUMA, Thermostat, Nimble, HeMem, TPP, Pond, Memtis, and a real-CXL characterization (Sun et al.); "The gap" paragraph; numbered references with DOIs; course material used (Thread 1-3-2 pp. 4-5, Thread 1-2-2) |
| 3 | Methodology with all assumptions stated | Report §3: system diagram, simulator model, default-parameter table with the reason or source for each value, marked *assumed* where it is not measured or published, and its swept range, workloads, policies with exact decision rules; §9: simulator assumptions and the direction each one biases the results |
| 4 | Baselines, including an oracle or upper bound | Static first touch (baseline); static oracle (best static placement, knows the whole trace); all-local (upper bound); follow-up: per-phase oracle, paying and with free moves (§8) |
| 5 | Quantitative evaluation with sensitivity analysis | §5: 4 workloads x 7 policies; §6: 6 one-at-a-time sweeps (local capacity, remote latency, migration cost, copy bandwidth, phase length, page size) plus tuning sweeps for both policy knobs; §8: the same sweeps for the new rules, plus a sampling sweep. 1,089 runs, medians of 3 seeds, min-max whiskers |
| 6 | Honest analysis: negative results, failed ideas, sensitivity to assumptions, next steps | §7: five regimes where migration hurts; §8: four of nine pre-registered predictions failed and are reported as failed; §9: failed ideas, assumptions checked against the data, sensitivity of the policy ranking; §10: next steps |
| 7 | Reproducibility: README with exact setup and commands, scripts/configs, raw data (CSV), plots generated from scripts, one command | [README](../README.md) and §11; `python scripts/run.py all` rebuilds, tests, reruns all 1,089 runs and regenerates every table and figure byte for byte; [experiments/config.json](../experiments/config.json); [data/raw.csv](../data/raw.csv), [data/followup.csv](../data/followup.csv) |
| 8 | AI-use note in the report and README | §12, README "AI use", [AI-USE.md](../AI-USE.md): what the student did (project, prompt, workload and settings scripts, measured latency, hand checks of three results), what the AI did, what was checked, and the limits |

## Rubric categories (200)

| Category | Pts | Evidence |
|---|---:|---|
| Literature / context | 20 | §2: eight works, each tied to the part of this study it relates to (e.g. Memtis huge-page splitting ↔ the page-size result; Nimble ↔ the migration-cost sweeps; Pond ↔ the remote-latency default); the gap; numbered references with DOIs and pages, checked against each paper's abstract and record; course slides |
| Problem definition and design clarity | 40 | Summary and §1: one question ("when does a move pay off?") tied to the class formula, with the break-even number computed for the defaults (19.6 accesses); §3: model diagram, parameter table, workloads chosen so each isolates one behaviour, policy table with exact rules; all policy settings fixed before any results |
| Implementation / model rigor | 45 | [src/pagesim.c](../src/pagesim.c): two tiers, LRU demotion, background copies on a shared link that delay demand traffic, migration overhead on the triggering access, latency histogram; self-checked invariants after every run; **35 checks** in [tests/test_pagesim.py](../tests/test_pagesim.py) against closed forms (all-local and all-remote latency, mean-latency identity, time and traffic conservation, determinism, break-even formula, one-window oracle = static oracle, `--sample 1` = unsampled); **27 data checks** in [tests/validate_data.py](../tests/validate_data.py); identical results on Windows/GCC and macOS/clang |
| Quantitative analysis and insight | 45 | Every claim backed by a table: speedup, local-hit share, pages moved, copy traffic, mean/p95/p99/p99.9 latency, link utilization; insights that go beyond the numbers: "more local hits ≠ faster" (80% vs 65% hits, 23x fewer moves), tuned-rule fragility, the safety-vs-speed trade-off of the rate rule, "threshold T breaks at sampling period S ≈ T", and "about half the possible gain is lost to the cost of moving, not to not knowing the future" (1.27x vs 1.47x). Every failure traced back to the class formula: the expected N never arrives |
| Reproducibility and AI-use transparency | 20 | One command; deterministic seeds; raw data in CSV and JSONL; tables and figures generated only by scripts; follow-up predictions committed before the runs (git history: `a818069` precedes the data); [AI-USE.md](../AI-USE.md) lists what the AI did, what was checked, the bugs found, and the limits of its work |
| Presentation and report quality | 30 | [report/report.pdf](../report/report.pdf) (11 pages, about 10 of body; source [report.md](../report/report.md)): plain-language summary first, numbered sections, a system diagram, labelled speedup charts and a figure for every sweep, tables with units and seed ranges; an 11-slide deck [report/slides.pdf](../report/slides.pdf) with [talking points](../report/slides_outline.md) |

## Before submitting

- [x] Student sections of [AI-USE.md](../AI-USE.md) and report §12 filled in.
- [x] Related-work summaries checked against each paper's abstract and bibliographic record; references added.
- [x] Report and slides exported to PDF.
- [ ] Add your name (and anything else your course requires on the cover) to the report and slides.
