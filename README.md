# Track B: When should pages move between fast and slow memory?

ECSE 4320/6320 Track B research project, topic 3: page migration in heterogeneous memory.

## What I am doing, in one paragraph

Newer servers can add a second, slower kind of main memory next to normal DRAM. An example is a CXL memory expander, which sits on a PCIe-like link. The operating system then has to decide which pages live in the small, fast local DRAM and which live in the big, slow remote memory. It can also **move** (migrate) a page later, if the page turns out to be hot. Moving a page is not free: the OS has to copy 4 KiB over the link, update the page table and flush TLBs. This project asks **when that move pays for itself, and when it makes things worse**. I wrote a trace-driven simulator in C, ran six placement policies on four access patterns, and swept every major cost (capacity, remote latency, migration cost, copy bandwidth, how long a hot set lasts, and page size). The class slide on migration (Thread 1-3-2, p. 4) gives the rule to beat: migrate only if `N x (L_remote - L_local) > C_migration`, where N is how many more times the page will be used.

## Main results

| Phase-changing workload (the main case) | Throughput, M accesses/s | vs static | Pages moved | Copy traffic | p99.9 latency |
|---|---:|---:|---:|---:|---:|
| Static placement, first touch (baseline) | 4.39 | 1.00x | 0 | 0 MiB | 252 ns |
| Promote on every remote touch | 1.18 | **0.27x** | 684,169 | 5,345 MiB | 4,252 ns |
| Access count, threshold 4 | 4.92 | 1.12x | 35,520 | 278 MiB | 4,252 ns |
| Access count, threshold 16 (tuned) | **5.42** | **1.23x** | 6,286 | 49 MiB | 4,252 ns |
| Cost-aware (mine, untuned) | 5.28 | 1.20x | 1,548 | 12 MiB | **252 ns** |
| Static oracle (knows the whole trace) | 5.88 | 1.34x | 0 | 0 MiB | 252 ns |
| Everything local (upper bound) | 7.04 | 1.60x | 0 | 0 MiB | 122 ns |

1. **Migrating too eagerly is a disaster.** Promoting a page on every remote touch made the program 3.7x *slower* than never migrating. Each move costs about 2.5 µs, but at 128 ns saved per access a page needs about 20 more uses before the move pays off. Most pages never get them.
2. **The best fixed setting is not the most robust one.** A simple access counter with a well-chosen threshold (16) was the fastest policy at the default settings. But it lost to doing nothing at all when migrations got expensive (32 µs: 3.59 vs 4.39). With 64 KiB pages it was 2.9x slower than doing nothing (1.50 vs 4.32).
3. **The cost-aware policy is the most robust.** It applies the slide's break-even rule, plus a safety margin and a check that the link is not already busy copying. It was never worse than static placement in any sweep of the phase workload, and it moved 4-23x fewer pages than the counters. It also kept the p99.9 latency at 252 ns, because so few accesses triggered a migration stall. It still only closed 60% of the gap to the static oracle.
4. **"More local hits" is the wrong goal.** The threshold-4 counter got 80% of accesses local, against 65% for cost-aware, and was still slower, because it paid for 23x more moves.
5. **My policy has a real failure case.** On a one-pass streaming scan it was 14% slower than static. Its counts reach the break-even point only near the end of each page's burst, so it pays for the move just as the page stops being used.

## 1. Proposal

- **Problem.** Decide, online, which 4 KiB pages belong in a small fast tier, and when to move them, given that moving costs time and link bandwidth.
- **Motivation.** CXL memory lets servers add capacity cheaply, but at roughly 1.5-3x the latency of local DRAM. Linux already migrates pages (NUMA balancing, TPP), so the question is no longer whether to migrate but how carefully.
- **Baseline.** Static first-touch placement: pages go local until local is full, then remote, and never move. This is what happens with migration turned off.
- **Expected contribution.** (1) A small, tested simulator where every cost is a parameter. (2) A policy that applies the course's break-even rule directly, with hysteresis and bandwidth awareness. (3) A map of when migration helps and when it hurts.
- **Scope.** One application thread, one memory access at a time, two tiers, synthetic traces. No real hardware, kernel or CXL device.
- **Risks.** Synthetic traces may not look like real programs; parameter values are uncertain; the simulator could have bugs. Mitigations: sweep every parameter instead of trusting one value, explain why each default was chosen, and check the simulator against closed-form answers (section 4).
- **Metrics.** Throughput (accesses per simulated second), share of accesses served locally, pages migrated, migration traffic, link busy time, and mean/p50/p95/p99/p99.9 access latency.

## 2. Related work

- **Linux NUMA balancing (AutoNUMA).** Periodically unmaps pages so the next access takes a "hint fault", then migrates the page toward the CPU that touched it. That is close to my promote-on-touch policy, which is why real kernels rate-limit it.
- **Thermostat** (Agarwal and Wenisch, ASPLOS 2017). Places cold data in slow memory using huge pages, sampling to estimate how much slowdown a page would cause.
- **Nimble** (Yan et al., ASPLOS 2019). Makes the migration mechanism cheaper (parallel and concurrent copies, exchanging pages instead of two moves). My `mig_overhead` and `mig_gbs` sweeps show why that matters.
- **HeMem** (Raybuck et al., SOSP 2021). Samples memory accesses with hardware counters, classifies pages as hot or cold by count, and migrates asynchronously. My access-count policy is a simplified version of that idea.
- **TPP** (Maruf et al., ASPLOS 2023). Meta's CXL tiering for Linux: demotes cold pages early to keep room free in local memory, and promotes hot pages from CXL carefully to avoid ping-pong.
- **Pond** (Li et al., ASPLOS 2023). CXL memory pooling for cloud servers. It measures the extra latency of pooled memory and keeps latency-sensitive data local.
- **Memtis** (Lee et al., SOSP 2023). Picks the hot/cold threshold dynamically from a histogram, and splits huge pages whose 4 KiB pieces differ in hotness. That is exactly the effect behind my page-size result (section 6).

My simulator does not reproduce any of these systems. It isolates the one decision they all make, "is this page worth moving now?", and measures it under controlled costs.

**Course material used.** Thread 1-3-2, p. 4: the migration break-even rule that the cost-aware policy is built on. Thread 1-3-2, p. 5: page size trade-offs. The latency-versus-load ideas from Thread 1-2-2 explain why copies on a shared link slow down ordinary remote accesses.

## 3. Method

### The simulator (`src/pagesim.c`)

The program issues memory accesses one at a time. Each access stands for a last-level-cache miss, and before each one the program computes for `gap` ns. An access to a local page costs `lat_local`. An access to a remote page costs `lat_remote`, plus the time the request spends on the link, plus any wait behind a migration copy already using the link.

A **migration** has two costs:
- **Software overhead** (`mig_overhead`, the page-table update and TLB shootdown). It is charged right away to the access that triggered the move, which is how a hint-fault migration behaves.
- **The copy** (`page size / mig_gbs`). It runs in the background on the link, using only time the link is not serving demand traffic. The page keeps being served from remote memory until the copy finishes.

When local memory is full, promoting a page first demotes the least recently used local page, which costs a second migration. Simulated time is the sum of every compute gap and every access latency, so stalls caused by migration show up in both the throughput and the tail latency.

After every run the simulator checks its own bookkeeping. Local plus remote accesses must equal the total, local occupancy must never exceed capacity, and the LRU list must match the set of local pages. It exits with an error if any check fails.

### Default parameters and why

| Parameter | Default | Why | Swept |
|---|---:|---|---|
| Local latency | 122 ns | Measured on our Ryzen 5 5500 (class project 2, random chain at 64 MiB) | fixed |
| Remote latency | 250 ns | About 2x local, in the range published for CXL expanders | 170-600 ns |
| Compute gap per access | 20 ns | A memory-bound program | fixed |
| Link bandwidth (demand) | 32 GB/s | About one direction of a PCIe 5.0 x8 link | fixed |
| Copy bandwidth | 8 GB/s | The share of the link the kernel gives background copies | 1-32 GB/s |
| Software cost per migration | 2 µs | Page-table update + TLB shootdown; reported in the µs range | 0.5-32 µs |
| Footprint | 256 MiB (65,536 pages) | Large enough for 4 M accesses, small enough to run in a second | fixed |
| Local capacity | 25% of footprint | A 1:3 local:remote split | 6.25-75% |
| Page size | 4 KiB | The base page | 4 KiB, 64 KiB, 2 MiB |
| Accesses per run | 4,000,000 | Results vary by under 4% across seeds | fixed |

With these defaults the break-even rule says a page must be used **19.6 more times** to repay one move: (2,000 + 512) / (250 - 122).

### Workloads (synthetic, `make_trace` in the simulator)

Hotness is assigned per 4 KiB page, and the hot pages are scattered randomly through the footprint, as heap allocations would be.

- **stable**: Zipf-skewed accesses (a few pages very hot, a long cold tail). The hot set never changes.
- **phase**: the same skew, but every 500,000 accesses a different random set of pages becomes hot. This is the case where migration should help, and the main workload of the study.
- **uniform**: every page equally likely. There is nothing to learn, so any migration is waste.
- **scan**: one sequential pass over the whole footprint. Each page gets 64 accesses in a row and is never used again.

Synthetic traces are allowed by the project description when justified. Here they are the point: each one isolates a single behavior (skew, change, no locality, streaming), so a policy's win or loss can be explained.

### Policies

| Policy | Decision rule | Type (from the project list) |
|---|---|---|
| static (first touch) | Never migrate | baseline |
| static oracle | Before the run, put the most-accessed pages of the whole trace in local memory; never migrate | oracle (best possible static placement) |
| all local | Infinite local memory | upper bound |
| promote on touch | Promote on every remote access; demote the LRU page | recency |
| access count | Promote when a page's decaying count (halved every 100,000 accesses) reaches a threshold | access count / threshold |
| cost-aware (mine) | Promote only if `count x (L_remote - L_local) > h x (cost of the move + cost of evicting the victim)`, and only while fewer than 50 µs of copies are queued | threshold + hysteresis + bandwidth-aware |

All parameters of the cost-aware policy were set before any results existed (hysteresis h = 1.5). Section 6 shows what tuning would have changed.

## 4. Is the simulator right?

`python scripts/run.py test` runs 24 checks against answers known in advance. All pass.

- With everything local, every access costs exactly 122 ns. With nothing local, every access costs exactly 250 + 2 ns (latency plus link time).
- With uniform traffic and a fraction f of memory local, the hit rate is close to f, and the mean latency equals `hit x L_local + miss x L_remote` exactly.
  - The hit rate comes out slightly above f (0.514 at f = 0.5). This is real, not a bug: pages that happen to be accessed more often are touched earlier, so first touch favors them.
- For every policy, total time = accesses x (gap + mean latency), and migration traffic = moves x page size.
- The same seed gives an identical run, and an unknown policy name is rejected.
- The oracle never gets fewer local hits than first touch.
- The break-even count matches the slide formula.

## 5. Results across workloads

All numbers are medians of 3 seeds. The spread between seeds was under 4% in every condition (under 1.5% at the default settings), so the differences discussed here are well outside the noise. Full tables: [results/RESULTS.md](results/RESULTS.md). Raw data, one JSON line per run (495 runs): [data/raw.jsonl](data/raw.jsonl).

![Throughput by policy and workload](figures/main-throughput.svg)

| Speedup over static | stable | phase | uniform | scan |
|---|---:|---:|---:|---:|
| static oracle | 1.04x | 1.34x | 1.02x | 1.00x |
| promote on touch | 0.20x | 0.27x | 0.07x | 1.25x |
| access count, threshold 4 | 0.99x | 1.12x | 0.41x | 1.23x |
| access count, threshold 16 | 1.00x | 1.23x | 1.00x | 1.12x |
| cost-aware | 1.00x | 1.20x | 1.00x | 0.86x |

- **stable:** first touch already puts the hot pages local, because hot pages get touched first. The oracle is only 4% better, so there is almost nothing for migration to gain. The cost-aware policy correctly moves nothing.
- **phase:** this is where migration matters. Static placement keeps the first phase's hot pages forever, so only 34% of accesses are local.
- **uniform:** no page is hotter than another, so every move is waste. The threshold-4 counter still moved 343,706 pages, because random bursts push some pages over the threshold, and ran at 0.41x. Cost-aware moved none.
- **scan:** the one case where eager promotion wins (1.25x). A page that has just been touched is about to get 63 more accesses, so moving it immediately pays off.

## 6. Sensitivity

Each sweep changes one setting on the phase workload, with everything else at the defaults.

![Sweep over migration cost](figures/sweep-mig_overhead.svg)

| Setting changed | Static | Count (4) | Count (16) | Cost-aware | What it shows |
|---|---:|---:|---:|---:|---|
| Migration cost 0.5 µs | 4.39 | **5.66** | 5.56 | 5.49 | When moving is cheap, eager policies win |
| Migration cost 32 µs | 4.39 | 1.36 | 3.59 | **4.80** | When moving is expensive, only the cost check survives |
| Copy bandwidth 1 GB/s | 4.39 | 4.28 | **5.26** | 5.11 | Count (4) drops below static on a slow link; cost-aware backs off to 620 moves |
| Remote latency 170 ns | 5.72 | 5.34 | **6.16** | 6.14 | Small gap: each move saves less, so eager moving loses |
| Remote latency 600 ns | 2.18 | **3.67** | 3.55 | 3.55 | Big gap: every policy that moves pages wins big |
| Local capacity 6.25% | 3.96 | 3.83 | **5.07** | 4.91 | A small local tier makes the threshold-4 counter thrash |
| Hot set lasts 10,000 accesses | 4.20 | 3.01 | 4.41 | **4.47** | Fast phase changes: moves rarely pay off |
| Hot set lasts 2,000,000 accesses | 4.95 | 5.78 | **5.85** | 5.69 | Long phases: moves have time to pay off |
| Page size 64 KiB | 4.32 | 1.46 | 1.50 | **4.96** | Each copy is 16x bigger, but the counters keep moving pages |
| Page size 2 MiB | 4.25 | 1.93 | 1.93 | **4.39** | Even the oracle gains little (4.53): hot and cold data share pages |

Figures for every sweep are in [figures/](figures/): `sweep-local_frac.svg`, `sweep-lat_remote.svg`, `sweep-mig_overhead.svg`, `sweep-mig_gbs.svg`, `sweep-phase_len.svg`, `sweep-page_kib.svg`.

**Page size, in more detail.** With 2 MiB pages each "page" holds 512 base pages, and the hot base pages are scattered among cold ones. Putting a 2 MiB page local therefore brings mostly cold data along, so even the static oracle's gain drops from 1.34x to 1.07x. This is the hot/cold mixing problem that Memtis works around by splitting huge pages. My simulator does **not** model the TLB savings of huge pages, which were 8-12% on our Ryzen in the class project, so it understates the case for them.

**Tuning.** I set both policies' knobs before running anything, then swept them:

| Count threshold | 1 | 2 | 4 | 8 | **16** | 32 |
|---|---:|---:|---:|---:|---:|---:|
| Throughput | 1.18 | 3.42 | 4.92 | 5.35 | **5.42** | 5.36 |

| Cost-aware margin h | 0.25 | **0.5** | 1 | 1.5 (default) | 3 | 6 |
|---|---:|---:|---:|---:|---:|---:|
| Throughput | 5.39 | **5.41** | 5.34 | 5.28 | 5.16 | 5.04 |

Tuned on this workload, both policies reach about 5.4. Picking those values from the same runs I report would be overfitting, so the main tables keep the defaults chosen in advance. The tuned counter is included as its own row to keep the comparison fair.

## 7. Where migration hurts

The project asks for at least one regime where migration hurts. There are several:

1. **No locality** (uniform): the threshold-4 counter runs at 0.41x and promote-on-touch at 0.07x.
2. **Eager promotion on any workload**: 0.20-0.27x on stable and phase.
3. **Expensive moves** (32 µs) or **large pages** (64 KiB): both counter policies drop below static, to as low as 0.31x.
4. **Short-lived hot sets** (10,000 accesses per phase): the threshold-4 counter runs at 0.72x.
5. **Streaming, for my own policy**: cost-aware runs at 0.86x on the scan workload.

All five follow from the slide's rule. Migration hurts whenever the future accesses N that a policy expects do not arrive before the page cools down.

## 8. Honest limits and next steps

- **One outstanding miss at a time.** Real cores overlap several misses, which hides part of the remote latency and makes migration worth less than shown here.
- **Free, perfect access counts.** The policies see exact per-page counts at no cost. Real systems sample them with hint faults or hardware counters, which costs time and misses pages. This flatters both counter-based policies.
- **No caches or TLB.** Every access is treated as a cache miss, and the TLB benefit of huge pages is ignored.
- **Synthetic traces only.** The next step is to replay real miss traces, for example from Intel PIN or gem5, through the same simulator.
- **The static oracle is not the true optimum.** A dynamic oracle that knows when each phase starts would be stronger. No online policy reached even the static oracle here.
- **The scan failure has a known fix.** Remembering how fast a page's count is rising, not just its value, would let the cost-aware policy act early on streams.
- **Writes are tracked but not charged.** Writing back a dirty page on demotion would make demotions cost more.

## 9. Reproduce

Requirements: Python 3 and GCC with `gcc` on the PATH. We used GCC 16.2 from w64devkit on Windows 11. Nothing else is needed: the figures come from the repo's own dependency-free plotter, `common/charts.py`.

```text
python track-b-page-migration/scripts/run.py all
```

This builds the simulator, runs the 24 checks, runs all 495 experiments (about 30 s on 6 cores) and regenerates [results/RESULTS.md](results/RESULTS.md) and [figures/](figures/). Every run is deterministic for a given seed, so the regenerated files should match the committed ones exactly. A single run looks like:

```text
track-b-page-migration/build/pagesim.exe --workload phase --policy cost --mig-overhead 8000
```

It prints one JSON line containing every setting and metric.

## 10. Files

```text
src/pagesim.c        the simulator (trace generator, tiers, migration engine, policies, self-checks)
scripts/run.py       build, tests, experiment list, analysis and figures
data/raw.jsonl       every run: settings + metrics (495 lines)
results/RESULTS.md   all generated tables
figures/*.svg        throughput plots for the main comparison, each sweep and each tuning knob
AI-USE.md            how AI tools were used for this project
```

## AI use

Claude Code (Anthropic) wrote the simulator, the scripts and tests, ran the experiments and drafted this README. Details, and what was checked: [AI-USE.md](AI-USE.md).
