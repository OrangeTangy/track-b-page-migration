# Follow-up study: plan and predictions (written before any follow-up run)

This file was committed before the follow-up experiments were run, so the predictions below are a genuine test, unlike the "assumptions vs findings" table in the main README. The results are in [../results/FOLLOWUP.md](../results/FOLLOWUP.md) and are discussed in the README, section 11.

The original 495-run study is unchanged. Its defaults, workloads and policies are reused here.

## Three additions

### 1. A rate-aware cost rule (`--policy rate`)

**Why.** The cost-aware rule estimated a page's future uses N from its decayed access count. On a scan, the count only reaches the break-even value near the end of a page's 64-access burst, so the rule pays for a move just as the page goes cold (0.86x static).

**Rule.** Same test as the cost-aware rule, `N x (L_remote - L_local) > h x (cost of the move + cost of evicting the victim)`, with the same h = 1.5 and the same 50 µs backlog limit. The difference is the estimate of N:

```text
N = max(decayed count,  rate x horizon)
rate = (K - 1) / (accesses since the page's K-th most recent access),   K = 4
horizon = 100,000 accesses  (the count decay period, so both estimates look the same distance ahead)
```

A page touched 4 times in a row has rate 1, so the rule moves it at its 4th access. The victim's N uses the same formula, so a page that was busy long ago is cheap to evict. All values are fixed now and will not be tuned.

### 2. Sampled access counts (`--sample S`)

**Why.** Every policy so far saw exact per-page counts for free. Real systems sample: PEBS records one access in S, and NUMA hint faults see only some accesses.

**Model.** Each access is seen with probability 1/S. A seen access adds S to the page's count (an unbiased estimate) and is the only time a count- or cost-based policy can act. Promote-on-touch is fault-driven and is not sampled. Sampling itself is free in this model, so it can only hurt; the question is how much and for which rules. S = 1 must reproduce the original runs exactly.

### 3. A per-phase oracle (`--policy window`)

**Why.** No online rule reached even the static oracle (1.34x on phase). The static oracle cannot follow a changing hot set, so it is a weak upper bound for the phase workload.

**Rule.** Time is cut into windows of `phase_len` accesses (on the phase workload, exactly the phases). At the start of the run the oracle places the hottest pages of the first window for free, as the static oracle does. At each later window boundary it knows the next window's per-page access counts, and swaps a remote page in for the coldest local page whenever `(f_in - f_out) x (L_remote - L_local) > 2 x (software cost + copy time)`. It pays the full migration cost through the same engine as every other policy.

## Predictions

| # | Prediction | Main evidence |
|---|---|---|
| P1 | `rate` fixes the streaming case: at least 1.15x static on scan (cost-aware was 0.86x, promote-on-touch 1.25x) | main table, scan |
| P2 | `rate` costs little elsewhere: within 5% of cost-aware on stable and phase | main table |
| P3 | `rate` wastes a few moves on uniform, from chance clusters of accesses, but stays at or above 0.97x static | main table, uniform |
| P4 | `rate` keeps the safety property: never below static in any of the six phase sweeps | sweep tables |
| P5 | With sampling, count-threshold rules degrade first: once S exceeds the threshold, one sample of a cold page is enough to move it. At S = 64, count (threshold 16) falls below static on phase | sampling table |
| P6 | `rate` degrades least under sampling, because it needs 4 samples close together, not one | sampling table |
| P7 | The per-phase oracle beats the static oracle on phase by a clear margin, at least 1.45x static | main table |
| P8 | Online rules close well under 70% of the gap from static to the per-phase oracle on phase | main table |
| P9 | On stable, the per-phase oracle gains almost nothing over the static oracle (within 2%) | main table |

## Runs

- **Main:** 4 workloads x {static, static oracle, per-phase oracle, count 16, cost-aware, rate} x 3 seeds.
- **Sweeps (phase):** the per-phase oracle and `rate` across the same six sweeps as the original study, x 3 seeds.
- **Sampling (phase):** S in {1, 4, 16, 64, 256} x {count 4, count 16, cost-aware, rate} x 3 seeds.
