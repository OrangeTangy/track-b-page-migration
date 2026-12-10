# AI-use note: Track B (page migration)

## Tools

| Tool | What it did |
|---|---|
| **Anthropic Claude Code** (Claude Opus 5.5), December 10 | Read the Track B project description and suggested topic 3 as the one feasible on a Windows machine in the time available. Wrote the simulator (`src/pagesim.c`), the runner, tests and analysis (`scripts/run.py`). Ran all 495 experiments, generated the tables and figures, and drafted `README.md` and this note. |

## What the student decided

- Chose topic 3 (page migration) from the options Claude laid out.
- *(Student: add here anything you checked, changed or rejected yourself.)*

## What was checked, and how

- **Correctness checks.** 24 automated checks compare the simulator against answers known in advance: all-local and all-remote latency, the closed-form mean latency, time and traffic conservation, determinism, oracle versus first touch, and the break-even formula from Thread 1-3-2, p. 4. The simulator also checks its own bookkeeping after every run and refuses to report a run that fails.
- **Bugs caught by the checks.** Two first-draft tests failed:
  - one compared against a rounded mean, so the simulator now prints more digits;
  - one assumed first touch gives a hit rate of exactly f, but it comes out slightly higher, for a real reason explained in the README.
- **Bugs caught during review.**
  - Unknown policy names were silently treated as "never migrate". They are now rejected, and a test covers it.
  - The first oracle placement used a quadratic selection loop; it was replaced with a sort.
- **Claims checked against the data.** Every claim in the README was checked against `results/RESULTS.md`, and the robustness claim ("cost-aware never lost to static in any phase sweep") with a script. One claim was wrong in the first draft: it said seed-to-seed spread was under 1.5%, when the worst case is 3.6%. It was corrected.

## Limits of the AI's work

- The related-work summaries in the README were written from the model's knowledge of those papers, not from rereading them. They should be checked against the papers before being relied on.
- The default parameters (remote latency, migration cost, link bandwidth) are reasoned estimates, not measurements. The only measured value is the 122 ns local latency, from our own class project. That uncertainty is why every one of these parameters is swept.
