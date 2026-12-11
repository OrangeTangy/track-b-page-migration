# AI-use disclosure: Track B (page migration)

## Approach

AI did most of the work on this project. Claude Code wrote the simulator, the run and analysis scripts and the tests, ran every experiment, and drafted the report and docs. The student chose the topic and directed the work. Nothing was accepted on the AI's word: every result had to pass automated checks against answers known in advance, and every number quoted in the report is recomputed from the raw data by a script.

> **TODO (student):** Replace or extend this paragraph with your own description of how the work was split, in your own words. Only describe work you actually did.

## Tools used

| Tool | What it did |
|---|---|
| **Anthropic Claude Code** (Claude Opus 5.5), December 10 | Read the Track B description and suggested topic 3 as the one feasible on a Windows machine in the time available. Wrote the simulator (`src/pagesim.c`), the runner and analysis (`scripts/run.py`) and the first 24 checks. Ran the 495 original experiments, generated the tables and figures, and drafted the README. |
| **Anthropic Claude Code** (Claude Opus 5.5), December 11 | Moved the project into its own repository. Wrote the follow-up plan and predictions (`docs/followup-plan.md`) and committed them before running anything. Added the rate-aware rule, sampled counts and the per-phase oracle, 11 more checks (`tests/test_pagesim.py`) and the data validator (`tests/validate_data.py`). Ran the 594 follow-up experiments. Drafted `report/report.md`, `report/slides_outline.md`, `docs/RUBRIC-AUDIT.md` and this note. |

## Student work

- Chose topic 3 (page migration) from the options Claude laid out.
- **TODO (student):** List what you did yourself, for example: runs you reviewed, numbers you checked by hand, code you read or changed, report sections you rewrote.

## What was checked, and how

- **Correctness checks (35).** Simulator runs are compared with answers known in advance:
  - all-local and all-remote latency;
  - the closed-form mean latency;
  - time and traffic conservation for every policy;
  - determinism;
  - oracle versus first touch;
  - the break-even formula from Thread 1-3-2, p. 4;
  - a one-window per-phase oracle reproducing the static oracle exactly;
  - `--sample 1` reproducing an unsampled run exactly.

  The simulator also checks its own bookkeeping after every run and refuses to report a run that fails.
- **Data checks (26).** `tests/validate_data.py` confirms that every planned run is present exactly once and that every row satisfies the accounting identities. It also recomputes each headline number in the report from the raw data.
- **Cross-platform reproduction.** The 495 original runs give identical numbers on Windows/GCC and macOS/clang.
- **Bugs caught by the checks.**
  - A first-draft test compared against a rounded mean, so the simulator now prints more digits.
  - A first-draft test assumed first touch gives a hit rate of exactly f. It comes out slightly higher, for a real reason explained in the report (§4).
  - A follow-up test used a trace shorter than one phase. That was fixed in the test, not the simulator.
  - The data validator's first version rejected per-phase oracle runs. A batch of moves at a phase boundary can push a single access past the latency histogram. This was confirmed to be real behaviour that does not affect the reported percentiles, and it is documented in the report (§4).
- **Bugs caught during review.**
  - Unknown policy names were silently treated as "never migrate". They are now rejected, and a test covers it.
  - The first oracle used a quadratic selection loop. It was replaced with a sort.
- **Claims corrected.** A first draft said seed-to-seed spread was under 1.5%. The worst case is 3.6%, and the text was corrected.
- **Failed predictions kept.** Four of the nine follow-up predictions failed (P4, P5, P7, P8) and are reported as failed. The free-moves oracle was added after P7 failed and is marked as such.

> **TODO (student):** Add anything you checked, changed or rejected yourself, with a concrete example: a number you verified by hand, AI output you changed, or a claim you rejected.

## Limits of the AI's work

- The related-work summaries were written from the model's knowledge of those papers, not from rereading them. They should be checked against the papers before being relied on.
- The default parameters (remote latency, migration cost, link bandwidth) are reasoned estimates, not measurements. The only measured value is the 122 ns local latency, from the class memory project. That uncertainty is why every one of these parameters is swept.
