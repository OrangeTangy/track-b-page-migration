# Track B: When should pages move between fast and slow memory?

ECSE 4320/6320 Advanced Computer Systems, Track B research project (topic 3: page migration in heterogeneous memory).

Some servers now have a small amount of fast local DRAM and a larger amount of slower memory attached over a link (CXL). The OS can move a busy page from slow to fast memory, but every move costs time. This project builds a simulator to find out **when moving pages pays off, when it makes a program slower, and what a good rule for deciding looks like**. It starts from the break-even rule in class (Thread 1-3-2, p. 4): move a page only if `N x (L_remote - L_local) > C_migration`.

**Start with [report/report.md](report/report.md).** It has the proposal, related work, method, results, sensitivity analysis, honest analysis and next steps. [docs/RUBRIC-AUDIT.md](docs/RUBRIC-AUDIT.md) maps each rubric item to where it is covered, and [AI-USE.md](AI-USE.md) describes how AI tools were used.

## Key findings

Phase workload (the hot set changes every 500,000 accesses), default costs, medians of 3 seeds:

| Policy | Speedup over never moving | Pages moved |
|---|---:|---:|
| Move on every slow access | 0.27x | 684,169 |
| Move after 16 uses (tuned) | 1.23x | 6,286 |
| Cost-aware rule (break-even formula) | 1.20x | 1,548 |
| Rate-aware cost rule (follow-up) | 1.24x | 4,894 |
| Perfect static placement (oracle) | 1.34x | 0 |
| Everything in fast memory (upper bound) | 1.60x | 0 |

- **Moving too eagerly is far worse than never moving** (0.27x): most pages never get the ~20 more uses a move needs to pay for itself.
- **More pages in fast memory does not mean faster.** Moving after 4 uses put 80% of accesses in fast memory and the cost-aware rule 65%, yet the cost-aware rule was faster, because it made 23x fewer moves.
- **Tuned thresholds are fragile; the cost-aware rule is the safe one.** The count-threshold rules fell to as low as 0.31x when moves got expensive or pages got bigger. The cost-aware rule never fell below never-moving in any sweep.
- **Big pages hurt placement.** With 2 MiB pages, hot and cold data share pages, and even perfect placement gains only 7%.
- **Follow-up, with nine predictions committed in advance (5 held, 4 failed):**
  - Reacting to the access *rate* fixes the cost-aware rule's streaming blind spot (0.86x to 1.23x), but the rule loses its safety: it fell to 0.91x with short-lived hot sets and 0.86x with 2 MiB pages.
  - Sampled counts break count-threshold rules exactly when the sampling period reaches the threshold.
  - An oracle that knows each phase in advance but pays for its moves still loses to the static oracle (1.27x vs 1.34x).

## Running it

Requirements: Python 3 (standard library only) and a C compiler available as `gcc`. Tested with GCC 16.2 on Windows 11 and Apple clang on macOS, which give identical results.

```text
python scripts/run.py all
```

This builds the simulator, runs the 35 correctness checks, runs all 1,089 experiments (about 75 s on 8 cores), regenerates every table and figure, and runs the 26 data checks. Runs are deterministic, so the regenerated files match the committed ones exactly. The steps can also be run one at a time: `build`, `test`, `collect`, `analyze`, `followup`, `validate`.

A single run prints one JSON line with every setting and metric:

```text
build/pagesim --workload phase --policy cost --mig-overhead 8000
```

## Layout

```text
report/report.md          the report (start here)
report/slides_outline.md  presentation outline
src/pagesim.c             the simulator: trace generator, two memory tiers, migration engine, policies, self-checks
experiments/config.json   experiment matrix: seeds, workloads, sweeps, tuning and sampling values
scripts/run.py            build, run, analyze and plot; scripts/charts.py is the SVG plotter
tests/test_pagesim.py     35 correctness checks against answers known in advance
tests/validate_data.py    26 checks on the committed data and on the numbers quoted in the report
data/                     raw results, one row per run: raw.csv (495 runs), followup.csv (594 runs), plus .jsonl
results/                  generated tables: RESULTS.md (original study), FOLLOWUP.md (follow-up)
figures/                  generated SVG plots
docs/followup-plan.md     follow-up predictions, committed before the follow-up runs
docs/RUBRIC-AUDIT.md      rubric item -> evidence
AI-USE.md                 how AI tools were used
```

## AI use

Claude Code (Anthropic) wrote the simulator, scripts and tests, ran the experiments and drafted the report and docs. [AI-USE.md](AI-USE.md) gives the details, what was checked, and the limits of the AI's work.
