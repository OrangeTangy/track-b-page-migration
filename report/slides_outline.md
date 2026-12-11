# Presentation outline (about 10 minutes, 10 slides)

Figures are in [../figures/](../figures/). Numbers are from [report.md](report.md).

1. **The question.** Servers now mix fast local DRAM with slower CXL memory. The OS can move busy pages to fast memory, but every move costs time. *When does moving a page pay off?*
   - Class rule (Thread 1-3-2, p. 4): move only if `N x (L_remote - L_local) > C_migration`. With our defaults, N must exceed about 20 more uses.

2. **What I built.** A C simulator: one access at a time, two tiers, LRU demotion, copies that share the link with demand traffic, and migration overhead paid by the program. It is checked by 35 tests against closed-form answers.
   - Show the model diagram from report §3.

3. **What I compared.** Baseline (never move), eager (move on every slow access), count thresholds (4, 16), a cost-aware rule built on the class formula, a static oracle, and all-local. Four workloads, each isolating one behaviour: stable, phase, uniform, scan.

4. **Main result.** `figures/main-throughput.svg`. On phase: eager 0.27x, count 16 1.23x, cost-aware 1.20x, static oracle 1.34x.
   - Takeaway: moving too eagerly is far worse than not moving at all.

5. **More local hits ≠ faster.** Count 4 had 80% local hits, cost-aware 65%, yet cost-aware was faster with 23x fewer moves. The cost of moving matters as much as where pages end up.

6. **Sensitivity: the tuned rule is fragile.** `figures/sweep-mig_overhead.svg`, `figures/sweep-page_kib.svg`. With 32 µs moves or 64 KiB pages, the counters fall to 0.31-0.35x, while cost-aware stays at or above 1.0x everywhere.
   - Big pages hurt placement: even the oracle gains only 7% with 2 MiB pages.

7. **Where migration hurts.** No locality; eager promotion; expensive moves or big pages; short-lived hot sets; streams for my own rule (0.86x). Every case is one where the expected N never arrived.

8. **Follow-up, with predictions written down first.** A rate-aware rule fixes streams (0.86x to 1.23x) and is the fastest on phase (1.24x), but drops to 0.91x with short phases and 0.86x with 2 MiB pages. Faster reaction costs safety.
   - Sampling (`figures/followup-sample.svg`): threshold T breaks when the sampling period S ≈ T.

9. **Knowing the future is not enough.** A per-phase oracle that pays for its moves gets 1.27x, below the static oracle (1.34x); with free moves it reaches 1.47x. About half the possible gain is lost to the cost of moving itself.
   - 4 of 9 predictions failed, and they are reported as failed.

10. **Takeaways and next steps.** The safe rule weighs cost against benefit; the fast rule needs a bounded estimate of how long a page stays hot. Next: real program traces, overlapping misses, learning the horizon online. Everything reruns with one command.

**Backup slides:** the validation checklist (report §4), the parameter table with sources of each default (§3), and the AI-use summary (§12).
