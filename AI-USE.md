# AI-use disclosure: Track B (page migration)

## Approach

I chose the project and designed the prompt that defined it: the Track B requirements, scope, deliverables and metrics. I wrote the scripts for the use cases (the workload access patterns) and the overall settings such as page size and phase length, and supplied the measured input the model is built on, the 122 ns local-memory latency from our class memory project. Claude Code built the simulator around those, wrote the run and analysis scripts and the tests, ran the experiments, ran verification across all of it, and drafted the report and docs. Nothing was accepted on the AI's word: every result had to pass automated checks against answers known in advance, and every number quoted in the report is recomputed from the raw data by a script.

## Tools used

| Tool | What it did |
|---|---|
| **Anthropic Claude Code** (Claude Opus 5.5), December 10 | Read the Track B description and suggested topic 3 as the one feasible on a Windows machine in the time available. Built the simulator (`src/pagesim.c`) around the student's workload and settings scripts, and wrote the runner and analysis (`scripts/run.py`) and the first 24 checks. Ran the 495 original experiments, generated the tables and figures, and drafted the README. |
| **Anthropic Claude Code** (Claude Opus 5.5), December 11 | Moved the project into its own repository. Wrote the follow-up plan and predictions (`docs/followup-plan.md`) and committed them before running anything. Added the rate-aware rule, sampled counts and the per-phase oracle, 11 more checks (`tests/test_pagesim.py`) and the data validator (`tests/validate_data.py`). Ran the 594 follow-up experiments. Drafted `report/report.md`, `report/slides_outline.md`, `docs/RUBRIC-AUDIT.md` and this note. |

## Student work

- Chose the project: topic 3, page migration in heterogeneous memory.
- Designed the prompt that set the project's requirements, scope, deliverables, planned metrics and working rules, including the rule that no result is claimed unless code produced it.
- Wrote the scripts for the use cases (the workload access patterns: stable, phase, uniform, scan) and for the overall settings such as page size and phase length.
- Supplied the measured local-memory latency (122 ns, Ryzen 5 5500, class project 2) that anchors the model's costs.
- **Checked three results by hand.** I worked these out myself and compared them with the tables:
  - **Break-even count (19.6 uses).** A 4 KiB copy at 8 GB/s takes 4096 / 8 = 512 ns, so the formula gives (2000 + 512) / (250 − 122) = 19.6. This matches "about 20 more uses" in the report.
  - **All-local throughput (7.04 M accesses/s).** Each access is 20 ns of compute plus 122 ns of memory, 142 ns in total, and 1000 / 142 = 7.04. This matches the "all local (bound)" row.
  - **Remote latency (252 ns).** 250 ns plus the time a 64-byte line spends on a 32 GB/s link (64 / 32 = 2 ns) gives 252 ns. This is why p99.9 is exactly 252 ns in so many rows.

## What was checked, and how (I used my own judgement and intuition to make sure the AI outputs worked and the solution made sense)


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
- **Data checks (27).** `tests/validate_data.py` confirms that every planned run is present exactly once and that every row satisfies the accounting identities. It also recomputes each headline number in the report from the raw data.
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
- **Checked three results by hand.** I worked these out myself and used my own judgement to determine the AI's result.
  - **Break-even count (19.6 uses).** A 4 KiB copy at 8 GB/s takes 4096 / 8 = 512 ns, so the formula gives (2000 + 512) / (250 − 122) = 19.6. This matches "about 20 more uses" in the report.
  - **All-local throughput (7.04 M accesses/s).** Each access is 20 ns of compute plus 122 ns of memory, 142 ns in total, and 1000 / 142 = 7.04. This matches the "all local (bound)" row.
  - **Remote latency (252 ns).** 250 ns plus the time a 64-byte line spends on a 32 GB/s link (64 / 32 = 2 ns) gives 252 ns. This is why p99.9 is exactly 252 ns in so many rows.


## Limits of the AI's work

- The related-work summaries were first written from the model's knowledge of the papers. They were then checked against each paper's abstract and bibliographic record (DOI, venue, pages) found by web search, and one summary (Pond) was corrected. The full texts were not reread.
- The default parameters (remote latency, migration cost, link bandwidth) are reasoned estimates, not measurements. The only measured value is the 122 ns local latency, from the class memory project. That uncertainty is why every one of these parameters is swept.
