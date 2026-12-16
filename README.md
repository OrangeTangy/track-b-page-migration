# Track B: When should pages move between fast and slow memory?

ECSE 4320/6320 Advanced Computer Systems, Track B research project (topic 3: page migration in heterogeneous memory).

## In plain terms

**The idea.** Picture working at a small desk with a big filing cabinet across the room. Papers on the desk are quick to grab, and papers in the cabinet take a walk. When you notice you keep walking to the cabinet for the same folder, you can bring it to the desk. But the trip to move it costs time, and the desk is small, so something else has to go back to the cabinet. *Moving a folder is only worth it if you'll use it enough times afterwards to win back the trip.*

Computers now have the same set-up. A small amount of fast memory sits next to the processor (the desk), and a larger amount of slower memory sits further away (the cabinet). The operating system decides which pieces of a program's data, called *pages*, sit where, and it can move them while the program runs.

**What we did.** We wrote a simulator: a program that pretends to be this two-level memory and counts how long everything takes. We fed it four kinds of program behaviour:
- the same data stays busy;
- the busy data changes every so often;
- every piece of data is equally busy;
- one straight pass through all the data.

We then compared rules for when to move a page: never, every time, after a page has been used a few times, and a rule of our own that weighs the cost of a move against what it will save. We also compared against "cheating" rules that know the future, to see what the best possible result would be.

**What we found.**
1. **Moving too eagerly is a disaster.** Moving a page every time it's used from slow memory made programs almost 4x slower than never moving anything. Most pages aren't used enough afterwards to win back the trip.
2. **Moving only helps when the busy data changes over time.** When it does, a sensible rule made programs about 20% faster.
3. **Having more data in fast memory isn't the same as being faster.** A rule that kept more data close by still lost, because it spent too much time moving things.
4. **A rule tuned to be fastest in one situation can be the worst in another.** The rule that weighs cost against benefit was never worse than doing nothing, in any situation we tried. That makes it the safe choice.
5. **Reacting faster is a trade-off.** A quicker version of our rule fixed its one weak spot, but it lost the "never worse than doing nothing" guarantee.
6. **Even knowing the future doesn't help much if moving is expensive.** About half of the possible gain is eaten by the cost of the moves themselves.

The rest of this page, and the full report, go into the details.

## In depth

Some servers now have a small amount of fast local DRAM and a larger amount of slower memory attached over a link (CXL). The OS can move a busy page from slow to fast memory, but every move costs time. This project builds a simulator to find out **when moving pages pays off, when it makes a program slower, and what a good rule for deciding looks like**. It starts from the break-even rule in class (Thread 1-3-2, p. 4): move a page only if `N x (L_remote - L_local) > C_migration`.

**Start with [report/report.md](report/report.md)** ([PDF](report/report.pdf), [slides](report/slides.pdf)). It has the proposal, related work, method, results, sensitivity analysis, honest analysis and next steps. [docs/RUBRIC-AUDIT.md](docs/RUBRIC-AUDIT.md) maps each rubric item to where it is covered, and [AI-USE.md](AI-USE.md) describes how AI tools were used.

### Key findings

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

### Running it

Requirements: Python 3 (standard library only) and a C compiler available as `gcc`. Tested with GCC 16.2 on Windows 11 and Apple clang on macOS, which give identical results.

```text
python scripts/run.py all
```

This builds the simulator, runs the 35 correctness checks, runs all 1,089 experiments (about 75 s on 8 cores), regenerates every table and figure, and runs the 27 data checks. Runs are deterministic, so the regenerated files match the committed ones exactly. The steps can also be run one at a time: `build`, `test`, `collect`, `analyze`, `followup`, `validate`.

A single run prints one JSON line with every setting and metric:

```text
build/pagesim --workload phase --policy cost --mig-overhead 8000
```

### Layout

```text
report/report.md          the report (start here); report.pdf is the same report as a PDF
report/slides.md          slide deck source; slides.pdf is the rendered deck
report/slides_outline.md  presentation outline with talking points
src/pagesim.c             the simulator: trace generator, two memory tiers, migration engine, policies, self-checks
experiments/config.json   experiment matrix: seeds, workloads, sweeps, tuning and sampling values
scripts/run.py            build, run, analyze and plot; scripts/charts.py is the SVG plotter
scripts/build_pdf.py      optional: builds report.pdf and slides.pdf (needs `markdown` and Chrome)
tests/test_pagesim.py     35 correctness checks against answers known in advance
tests/validate_data.py    27 checks on the committed data and on the numbers quoted in the report
data/                     raw results, one row per run: raw.csv (495 runs), followup.csv (594 runs), plus .jsonl
results/                  generated tables: RESULTS.md (original study), FOLLOWUP.md (follow-up)
figures/                  generated SVG plots, plus the hand-drawn system-diagram.svg
docs/followup-plan.md     follow-up predictions, committed before the follow-up runs
docs/RUBRIC-AUDIT.md      rubric item -> evidence
AI-USE.md                 how AI tools were used
```

### AI use

The student chose the project, designed the prompt that defined it, supplied the measured 122 ns latency and checked three results by hand. Claude Code (Anthropic) built the simulator, including the workloads and the settings swept, wrote the run and analysis scripts and tests, ran the experiments and verification, and drafted the report and docs. [AI-USE.md](AI-USE.md) gives the details, what was checked, and the limits of the AI's work.
