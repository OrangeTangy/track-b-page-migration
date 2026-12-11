# When should pages move between fast and slow memory?

**ECSE 4320/6320 Advanced Computer Systems, Track B research project (topic 3: page migration in heterogeneous memory).** Repository: [OrangeTangy/track-b-page-migration](https://github.com/OrangeTangy/track-b-page-migration). Rubric map: [docs/RUBRIC-AUDIT.md](../docs/RUBRIC-AUDIT.md).

## Summary

Some newer servers have two kinds of main memory: a small amount of fast local DRAM, and a larger amount of slower memory attached over a link (CXL). The operating system decides which pages of a program live in which kind. It can also **move** (migrate) a page from slow to fast memory once the page turns out to be busy.

Moving a page costs time. The OS must copy the page over the link, update the page table and flush TLBs. **The goal of this project is to find out when moving pages pays off, when it makes a program slower, and what a good rule for deciding looks like.** The starting point is the rule from class (Thread 1-3-2, p. 4): move a page only if

```text
N x (L_remote - L_local) > C_migration
```

where N is how many more times the page will be used. With my default numbers, a page has to be used about **20 more times** before moving it pays off.

On the phase workload, the main case:

| Policy | Throughput, M accesses/s | vs never moving | Pages moved | Copy traffic | p99.9 latency |
|---|---:|---:|---:|---:|---:|
| Never move (first touch, baseline) | 4.39 | 1.00x | 0 | 0 MiB | 252 ns |
| Move on every slow access | 1.18 | **0.27x** | 684,169 | 5,345 MiB | 4,252 ns |
| Move after 4 uses | 4.92 | 1.12x | 35,520 | 278 MiB | 4,252 ns |
| Move after 16 uses (tuned) | **5.42** | **1.23x** | 6,286 | 49 MiB | 4,252 ns |
| Cost-aware (mine, untuned) | 5.28 | 1.20x | 1,548 | 12 MiB | **252 ns** |
| Perfect static placement (knows the future) | 5.88 | 1.34x | 0 | 0 MiB | 252 ns |
| Everything in fast memory (upper bound) | 7.04 | 1.60x | 0 | 0 MiB | 122 ns |

1. **Moving pages too eagerly is much worse than never moving them.** Moving on every slow access made the program 3.7x slower. Most pages are not used the ~20 more times needed to repay a move.
2. **Migration only clearly helps when the hot pages change.** When the hot set stays the same, placing pages where they are first touched is already within 4% of perfect, because hot pages get touched first. When it changes (phase), migration gains about 20% at the default costs, and up to 68% when slow memory is 600 ns.
3. **More pages in fast memory does not mean faster.** Moving after 4 uses served 80% of accesses from fast memory and my rule only 65%, yet mine was faster, because it made 23x fewer moves.
4. **The best-tuned rule is fragile.** "Move after 16 uses" was the fastest at the default costs. When moves got expensive (32 µs each) or pages got bigger (64 KiB), it became slower than never moving at all, by up to 2.9x.
5. **A rule that weighs cost against benefit is the safe choice.** My cost-aware rule was never slower than never moving, in any setting I swept on the phase workload. It also kept the worst-case (p99.9) latency at 252 ns, because so few accesses had to wait on a move. It closed only 60% of the gap to perfect placement, though.
6. **Big pages hurt placement.** With 2 MiB pages, hot and cold data share the same page, so even perfect placement gains only 7% instead of 34%.
7. **My rule has a blind spot: streaming.** On a single pass through memory it was 14% slower than never moving. It only realises a page is busy near the end of the page's burst of use, and pays for the move just as the page goes cold.

**Follow-up study (section 8).** A rate-aware version of my rule fixes the streaming blind spot (0.86x to 1.23x) and is the fastest online rule on phase (1.24x). But it loses the safety property: it drops below never-moving when hot sets are short-lived (0.91x) or pages are 2 MiB (0.86x). Under sampled counts, count-threshold rules break exactly when the sampling period reaches their threshold, while the cost-based rules barely notice. An oracle that knows each phase's hot set in advance, but must pay for its moves, still loses to the static oracle (1.27x vs 1.34x). Knowing the future is worth 1.47x only if moves are free.

## 1. Proposal

- **Problem.** Decide, online, which 4 KiB pages belong in a small fast tier, and when to move them, given that moving costs time and link bandwidth.
- **Motivation.** CXL memory lets servers add capacity cheaply, but at roughly 1.5-3x the latency of local DRAM. Linux already migrates pages (NUMA balancing, TPP), so the question is no longer whether to migrate but how carefully.
- **Baseline.** Static first-touch placement: pages go local until local is full, then remote, and never move. This is what happens with migration turned off.
- **Expected contribution.** (1) A small, tested simulator where every cost is a parameter. (2) A policy that applies the course's break-even rule directly, with hysteresis and bandwidth awareness. (3) A map of when migration helps and when it hurts.
- **Scope.** One application thread, one memory access at a time, two tiers, synthetic traces. No real hardware, kernel or CXL device.
- **Risks.** Synthetic traces may not look like real programs; parameter values are uncertain; the simulator could have bugs. Mitigations: sweep every parameter instead of trusting one value, explain why each default was chosen, and check the simulator against closed-form answers (section 4).
- **Metrics.** Throughput (accesses per simulated second), share of accesses served locally, pages migrated, migration traffic, link busy time, and mean/p50/p95/p99/p99.9 access latency.

## 2. Related work

- **Linux NUMA balancing (AutoNUMA)** [1]. Periodically unmaps pages so the next access takes a "hint fault", then migrates the page toward the CPU that touched it. That is close to my promote-on-touch policy, which is why real kernels rate-limit it.
- **Thermostat** (Agarwal and Wenisch, ASPLOS 2017) [2]. An application-transparent, huge-page-aware mechanism that moves rarely used data to cheaper, slower memory, keeping each application's slowdown under a limit the operator sets.
- **Nimble** (Yan et al., ASPLOS 2019) [3]. Makes the migration mechanism cheaper: huge-page migration, multi-threaded and concurrent copies, and exchanging two pages instead of two one-way moves. Together these raise raw migration throughput by over 15x. My `mig_overhead` and `mig_gbs` sweeps show why that matters.
- **HeMem** (Raybuck et al., SOSP 2021) [4]. Samples memory accesses with hardware counters instead of scanning page-table access bits, classifies pages as hot or cold by count, and migrates asynchronously in batches. My access-count policy is a simplified version of that idea.
- **TPP** (Maruf et al., ASPLOS 2023) [5]. Meta's CXL tiering for Linux, largely merged upstream in v5.18: demotes cold pages early to keep room free in local memory, and promotes hot pages from CXL carefully to avoid ping-pong.
- **Pond** (Li et al., ASPLOS 2023) [6]. CXL memory pooling for cloud servers. CXL memory adds roughly 70-90 ns over local DRAM, about 2x, so Pond predicts which VMs can tolerate pooled memory and keeps the rest local.
- **Memtis** (Lee et al., SOSP 2023) [7]. Picks the hot/cold threshold dynamically from a histogram, and splits huge pages whose 4 KiB pieces differ in hotness. That is exactly the effect behind my page-size result (section 6).
- **Real CXL devices** (Sun et al., MICRO 2023) [8]. Measured three real CXL memory devices on a CXL-ready Xeon and found that emulating CXL with a remote NUMA node misstates both its latency and its bandwidth. That is a reason to sweep the remote-tier costs here instead of trusting one value.

**The gap.** These systems each bundle a mechanism, a hotness estimate and a promotion rule, and each is evaluated on its own hardware and workloads, so it is hard to tell which part of a policy causes a win or a loss. None of them isolates the break-even decision from class and asks, under controlled and swept costs, *when* that decision pays off and when it backfires. That is the gap this project addresses.

My simulator does not reproduce any of these systems. It isolates the one decision they all make, "is this page worth moving now?", and measures it under controlled costs.

**Course material used.** Thread 1-3-2, p. 4: the migration break-even rule that the cost-aware policy is built on. Thread 1-3-2, p. 5: page size trade-offs. The latency-versus-load ideas from Thread 1-2-2 explain why copies on a shared link slow down ordinary remote accesses.

## 3. Method

![The simulated system](../figures/system-diagram.svg)

- **What I built:** a simulator in C (`src/pagesim.c`). It feeds a stream of 4 million memory accesses through a two-tier memory and adds up the time.
- **What it compares:** six placement rules (policies):
  - never move (the baseline)
  - move on every slow access
  - move after a page has been used a set number of times (two settings: 4 and 16)
  - my cost-aware rule, built on the class formula
  - two upper bounds: perfect static placement chosen with knowledge of the future, and "everything fits in fast memory"
- **What it runs on:** four access patterns:
  - **stable:** the same pages stay hot.
  - **phase:** the hot pages change every 500,000 accesses. This is the main case.
  - **uniform:** no page is hotter than another.
  - **scan:** one pass straight through memory.
- **How the costs are set:** the fast-memory latency is the 122 ns we measured on our Ryzen in class project 2. The other costs are estimates, so each one is swept over a wide range instead of trusted.
- **How it is checked:** 35 automated checks against answers known in advance (24 for the original study, 11 for the follow-up), plus 27 checks on the committed data (section 4). The simulator also refuses to report a run if its own bookkeeping doesn't add up.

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
| Remote latency | 250 ns | About 2x local; Pond [6] estimates CXL adds 70-90 ns (about 2x) over local DRAM. Assumed, so swept from a fast device to a slow remote one | 170-600 ns |
| Compute gap per access | 20 ns | A memory-bound program | fixed |
| Link bandwidth (demand) | 32 GB/s | One direction of a PCIe 5.0 x8 link (32 GT/s x 8 lanes), the physical layer CXL uses | fixed |
| Copy bandwidth | 8 GB/s | Assumed: the share of the link the kernel gives background copies (Nimble [3] shows this depends heavily on the copy mechanism) | 1-32 GB/s |
| Software cost per migration | 2 µs | Assumed: page-table update + TLB shootdown, in the microsecond range; Nimble [3] and HeMem [4] both target this cost | 0.5-32 µs |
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

## 4. Validation: is the simulator right?

`python scripts/run.py test` runs 35 checks against answers known in advance, and all pass. The 24 checks written for the original study are:

- With everything local, every access costs exactly 122 ns. With nothing local, every access costs exactly 250 + 2 ns (latency plus link time).
- With uniform traffic and a fraction f of memory local, the hit rate is close to f, and the mean latency equals `hit x L_local + miss x L_remote` exactly.
  - The hit rate comes out slightly above f (0.514 at f = 0.5). This is real, not a bug: pages that happen to be accessed more often are touched earlier, so first touch favors them.
- For every policy, total time = accesses x (gap + mean latency), and migration traffic = moves x page size.
- The same seed gives an identical run, and an unknown policy name is rejected.
- The oracle never gets fewer local hits than first touch.
- The break-even count matches the slide formula.

Beyond these simulator checks:

- **Follow-up checks (11 more, 35 in total).** `--sample 1` reproduces an unsampled run exactly; a per-phase oracle with a single window reproduces the static oracle exactly; the new rules obey the same time and traffic conservation; a zero sampling period is rejected. Code: [tests/test_pagesim.py](../tests/test_pagesim.py).
- **Data validation (27 checks).** [tests/validate_data.py](../tests/validate_data.py) checks the committed data without rerunning anything: every planned run is present exactly once per seed (495 + 594), every row satisfies the accounting identities, the CSV copies match, and every headline number quoted in this report is recomputed from the raw data.
- **Cross-platform reproduction.** The original 495 runs were made on Windows with GCC 16.2. Rerun on macOS with Apple clang, they give byte-identical numbers.
- **One effect found by the validator.** The per-phase oracle charges a whole batch of moves to the single access at a phase boundary, up to about 1 ms. A few such accesses (at most 7 per run) fall above the 200 µs latency histogram. The mean counts them exactly, and p99.9 is unaffected because they are far fewer than 0.1% of accesses.

## 5. Results across workloads

All numbers are medians of 3 seeds. The spread between seeds was under 4% in every condition (under 1.5% at the default settings), so the differences discussed here are well outside the noise. Full tables: [results/RESULTS.md](../results/RESULTS.md). Raw data, one JSON line per run (495 runs): [data/raw.jsonl](../data/raw.jsonl).

![Speedup over never moving, by policy and workload](../figures/main-throughput.svg)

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

![Sweep over migration cost](../figures/sweep-mig_overhead.svg)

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

Figures for every sweep are in [figures/](../figures/): `sweep-local_frac.svg`, `sweep-lat_remote.svg`, `sweep-mig_overhead.svg`, `sweep-mig_gbs.svg`, `sweep-phase_len.svg`, `sweep-page_kib.svg`.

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

## 8. Follow-up study: faster reactions, sampled counts and a per-phase oracle

The plan and nine predictions were written and committed before any of these runs: [docs/followup-plan.md](../docs/followup-plan.md). Full tables: [results/FOLLOWUP.md](../results/FOLLOWUP.md). Raw data: [data/followup.jsonl](../data/followup.jsonl) (594 runs). The original study's runs and numbers are unchanged.

### What was added

- **Rate-aware cost rule (`--policy rate`).** Same break-even test and the same settings as my cost-aware rule, but it estimates the future uses N as the larger of the decayed count and *recent rate x 100,000 accesses*. The rate comes from how quickly the page's last 4 accesses arrived. A page touched 4 times in a row is moved at its 4th access.
- **Sampled counts (`--sample S`).** The policy sees each access with probability 1/S, and a seen access counts for S, as with PEBS-style sampling. Count- and cost-based policies can only act on a seen access. Sampling is free in the model, so it can only hurt.
- **Per-phase oracle (`--policy window`).** At every phase boundary it knows the next phase's per-page counts. It swaps a hot remote page for the coldest local page when the known gain pays for both copies, and it pays the same migration costs as every other policy. After it lost to the static oracle, I added a free-moves variant of it (not in the plan) to measure what knowing the future is worth on its own.

### Results

![Follow-up: speedup over never moving, by policy and workload](../figures/followup-main.svg)

| Speedup over static | stable | phase | uniform | scan |
|---|---:|---:|---:|---:|
| static oracle | 1.04x | 1.34x | 1.02x | 1.00x |
| per-phase oracle (pays for moves) | 1.03x | 1.27x | 1.01x | 1.26x |
| per-phase oracle, free moves (bound) | 1.05x | 1.47x | 1.07x | 1.68x |
| access count, threshold 16 | 1.00x | 1.23x | 1.00x | 1.12x |
| cost-aware | 1.00x | 1.20x | 1.00x | 0.86x |
| **rate-aware cost (new)** | 1.00x | **1.24x** | 1.00x | **1.23x** |

### Predictions vs results

| # | Prediction | Result | Held? |
|---|---|---|---|
| P1 | Rate rule fixes streaming: at least 1.15x on scan | 1.23x (cost-aware was 0.86x). It now moves each page at its 4th access and serves 95% of accesses locally. | **Yes** |
| P2 | Within 5% of cost-aware on stable and phase | Stable identical. Phase 3% *faster* (5.44 vs 5.28), the best online rule at default costs. | Yes |
| P3 | At or above 0.97x on uniform | 1.00x. It made 205 moves out of 4 M accesses, from chance clusters. | Yes |
| P4 | Never below static in any phase sweep | **0.91x** with 10,000-access phases and **0.86x** with 2 MiB pages. Cost-aware's worst was 1.03x. | **No** |
| P5 | Under sampling, count 16 falls below static at S = 64 | It falls to 0.99x at S = 16, where one sample (worth 16) is enough to cross its threshold. Count 4 falls to 0.66x at S = 4, for the same reason. At S = 64 both recover to 1.14x. | Partly: right mechanism, wrong S |
| P6 | Rate rule degrades least under sampling | Best or tied at every S: 1.24x at S = 1, 1.16x at S = 64. Cost-aware barely moved either (1.20x to 1.14x). | Yes |
| P7 | Per-phase oracle at least 1.45x on phase | 1.27x, below the static oracle's 1.34x. With free moves: 1.47x. | **No** |
| P8 | Online rules close well under 70% of the static-to-per-phase-oracle gap | The rate rule closes 88% of it, because the paying oracle is weaker than expected. Against the free-moves bound it closes 51%. | No |
| P9 | On stable, per-phase oracle within 2% of static oracle | 1.1% below it | Yes |

### What this shows

1. **Reacting faster fixes the blind spot but costs the safety property.** The rate rule is right on streams and slightly better on phase. But "recent rate x 100,000 accesses" overestimates N whenever hot sets are short-lived. With 10,000-access phases it made 65,130 moves, against cost-aware's 4,352, and 260 ms of the run went to migration overhead. With 2 MiB pages, every page looks busy, and its 1,378 moves of 2 MiB each keep the link full, so ordinary remote accesses wait behind copies. This is the class rule's failure again: the expected N never arrives. Cost-aware is slow because it waits for evidence, and that same waiting is what keeps it safe.
2. **Sampling breaks threshold rules at one specific setting.** A count threshold T plus sampling period S fails when S is about T, because one sample of a cold page is then enough to move it. Count 16 fell from 1.23x to 0.99x at S = 16. At larger S the rules recover, because sampling also limits how often anyone can decide anything. At S = 256 all four rules made exactly the same 5,952 moves. Rules built on the cost formula hardly noticed sampling up to S = 16. So a kernel that samples should not use a fixed count threshold near its sampling period.
3. **Knowing the future is not enough if moves cost money.** The per-phase oracle knows every phase's hot set before it starts, yet at 25% local capacity it lost to the static oracle (1.27x vs 1.34x). Two things cost it: (a) local memory is big enough to hold the hottest pages of *every* phase at once, so the static oracle never needs to move anything; (b) at each boundary the oracle pays for hundreds of moves at once, and the newly hot pages stay remote until their copies finish. It wins only where moving is cheap or necessary: small local tiers (6.25%: 5.26 vs 5.19), 600 ns remote memory, 64 KiB and 2 MiB pages, and scans. With free moves it reaches 1.47x, so on phase about half of the possible gain is lost to the cost of migration itself, not to not knowing the future.
4. **Practical rule.** In this model, the safest online rule is still the plain cost-aware one (never below 1.03x across all sweeps). The fastest is the rate-aware one, and it is only safe if the horizon it assumes is bounded by how long hot pages actually stay hot.

### Limits

Every simulator assumption in section 9 still applies. In addition, the rate rule's 100,000-access horizon and K = 4 were fixed in advance and not tuned. Sampling is modelled as free, and real sampling has a cost. The per-phase oracle is greedy over one phase at a time, so it is not the best possible offline schedule. It is a bound on rules that know only the next phase.

## 9. Honest analysis

### Assumptions behind the design, checked against the data

These are the assumptions the project's design rested on, or that the class projects suggested. They were not written down as separate predictions before the runs, so read this as a check of the design, not a pre-registered test.

| What I assumed going in | What happened | Held? |
|---|---|---|
| Migration speeds things up when memory is tiered | Only when the hot set changes over time. With a stable hot set, first touch was already near-perfect. With no hot set (uniform), every move was wasted. | Partly |
| More accesses served from fast memory means a faster program | Moving after 4 uses beat my rule on fast-memory hits (80% vs 65%) but lost on speed. The cost of moving matters as much as where pages end up. | **No** |
| A rule built on the class break-even formula would beat simple counting | At default costs a well-tuned counter beat it (5.42 vs 5.28). Mine won only when costs got worse, but it never lost to doing nothing. | Partly: it is safer, not faster |
| The class formula is the right test for "should I move this page?" | Every case where migration hurt is one where the expected future uses N never arrived. But the formula needs a good guess of N, and my rule's guess was wrong for streaming. | Yes, as the rule; the hard part is estimating N |
| Bigger pages help, as huge pages did in class project 2 (8-12% faster) | For placement they hurt: a 2 MiB page mixes hot and cold data. The simulator does not count the TLB savings, so the real answer is a trade-off. | **No** (for placement) |
| My default costs (250 ns remote, 2 µs per move, 8 GB/s copies) are realistic | Unknown, so all of them were swept. The ranking of the policies changes with them, which is itself a finding: no fixed rule wins everywhere. | Not testable here |

The simulator itself also makes simplifying assumptions. These push the results in known directions:

| Simulator assumption | Effect on the findings |
|---|---|
| One memory access at a time (no overlapping misses) | Overstates how much slow memory hurts, so overstates the gain from any migration |
| Policies know exact per-page use counts for free | Flatters the counting rules and mine. Real systems must sample counts, at a cost |
| No caches or TLB modelled | Ignores the TLB benefit of big pages, so understates them |
| Synthetic access patterns | Each pattern isolates one behavior, but real programs mix them |
| Moving a dirty page back costs the same as a clean one | Understates the cost of demotions for write-heavy programs |

### Failed ideas and negative results

- **Eager migration.** Promote-on-touch was 0.20-0.27x on stable and phase, and 0.07x on uniform.
- **My cost-aware rule on streams** (0.86x on scan). Diagnosed and addressed in the follow-up.
- **The follow-up's fix lost the safety property.** The rate-aware rule fell below static with short phases (0.91x) and 2 MiB pages (0.86x).
- **The per-phase oracle was not a stronger bound once it pays for moves** (1.27x vs the static oracle's 1.34x). Prediction P7 failed.
- **Four of nine pre-registered predictions failed** (P4, P5, P7, P8). They are reported as failed, not reworded.
- **Bugs caught along the way.** Two first-draft tests were wrong (a rounded mean, and an exact-f hit-rate assumption). Unknown policy names were silently accepted until a test caught it. A follow-up test used a trace shorter than one phase. Details are in [AI-USE.md](../AI-USE.md).

### Sensitivity to assumptions

The ranking of the policies depends on the costs (section 6). "Move after 16 uses" is fastest at the default costs and slowest when moves are expensive. The rate-aware rule is fastest at the defaults and unsafe with short phases. The only rule that stayed at or above static at every sweep point, in both studies, is the plain cost-aware rule.

## 10. Next steps

- **Replay real programs.** Run real miss traces (for example from Intel PIN or gem5) through the same simulator, instead of synthetic patterns.
- **Add overlapping misses.** The model still issues one access at a time, which overstates the cost of remote memory.
- **Bound the rate estimate.** The rate-aware rule assumes a page keeps its current rate for 100,000 accesses. Learning that horizon online, for example from how long recent hot pages stayed hot, should recover the safety property it lost.
- **Charge for sampling.** Sampling is free in the model. Adding its cost would show when sampling more often stops paying for itself.

## References

1. Linux kernel documentation, "numa_balancing" (automatic NUMA balancing), in *Documentation for /proc/sys/kernel/*. https://docs.kernel.org/admin-guide/sysctl/kernel.html
2. N. Agarwal and T. F. Wenisch. "Thermostat: Application-transparent Page Management for Two-tiered Main Memory." *ASPLOS 2017*, pp. 631-644. https://doi.org/10.1145/3037697.3037706
3. Z. Yan, D. Lustig, D. Nellans and A. Bhattacharjee. "Nimble Page Management for Tiered Memory Systems." *ASPLOS 2019*, pp. 331-345. https://doi.org/10.1145/3297858.3304024
4. A. Raybuck, T. Stamler, W. Zhang, M. Erez and S. Peter. "HeMem: Scalable Tiered Memory Management for Big Data Applications and Real NVM." *SOSP 2021*, pp. 392-407. https://doi.org/10.1145/3477132.3483550
5. H. A. Maruf, H. Wang, A. Dhanotia, J. Weiner, N. Agarwal, P. Bhattacharya, C. Petersen, M. Chowdhury, S. Kanaujia and P. Chauhan. "TPP: Transparent Page Placement for CXL-Enabled Tiered-Memory." *ASPLOS 2023*, pp. 742-755. https://doi.org/10.1145/3582016.3582063
6. H. Li, D. S. Berger, L. Hsu, D. Ernst, P. Zardoshti, S. Novakovic, M. Shah, S. Rajadnya, S. Lee, I. Agarwal, M. D. Hill, M. Fontoura and R. Bianchini. "Pond: CXL-Based Memory Pooling Systems for Cloud Platforms." *ASPLOS 2023* (Distinguished Paper Award). https://www.microsoft.com/en-us/research/publication/pond-cxl-based-memory-pooling-systems-for-cloud-platforms/
7. T. Lee, S. K. Monga, C. Min and Y. I. Eom. "MEMTIS: Efficient Memory Tiering with Dynamic Page Classification and Page Size Determination." *SOSP 2023*. https://doi.org/10.1145/3600006.3613167
8. Y. Sun, Y. Yuan, Z. Yu, R. Kuper, I. Jeong, R. Wang, N. S. Kim, et al. "Demystifying CXL Memory with Genuine CXL-Ready Systems and Devices." *MICRO 2023*, pp. 105-121. https://doi.org/10.1145/3613424.3614256
9. ECSE 4320/6320 lecture slides: Thread 1-3-2 (memory tiering, migration break-even rule p. 4, page size p. 5) and Thread 1-2-2 (latency under load).

## 11. Reproducibility

Requirements: Python 3 (standard library only) and a C compiler available as `gcc`. We used GCC 16.2 (w64devkit) on Windows 11 for the original study, and Apple clang on macOS for the follow-up.

```text
git clone https://github.com/OrangeTangy/track-b-page-migration
cd track-b-page-migration
python scripts/run.py all
```

This one command builds the simulator, runs the 35 correctness checks, runs all 1,089 experiments (about 75 s on 8 cores), regenerates every table and figure, and then runs the 27 data checks. Every run is deterministic for a given seed, so the regenerated files match the committed ones byte for byte. A single run:

```text
build/pagesim --workload phase --policy cost --mig-overhead 8000
```

It prints one JSON line with every setting and metric.

| What | Where |
|---|---|
| Simulator | [src/pagesim.c](../src/pagesim.c) |
| Experiment matrix (seeds, sweeps) | [experiments/config.json](../experiments/config.json) |
| Build, run, analysis, plots | [scripts/run.py](../scripts/run.py), [scripts/charts.py](../scripts/charts.py) |
| Correctness checks / data checks | [tests/test_pagesim.py](../tests/test_pagesim.py), [tests/validate_data.py](../tests/validate_data.py) |
| Raw data, one row per run | [data/raw.csv](../data/raw.csv), [data/followup.csv](../data/followup.csv) (also as `.jsonl`) |
| Generated tables | [results/RESULTS.md](../results/RESULTS.md), [results/FOLLOWUP.md](../results/FOLLOWUP.md) |
| Figures | [figures/](../figures/) |
| Follow-up predictions (committed before the runs) | [docs/followup-plan.md](../docs/followup-plan.md) |
| This report and the slides as PDF (optional step: `pip install markdown`, needs Chrome) | `python scripts/build_pdf.py` → [report/report.pdf](report.pdf), [report/slides.pdf](slides.pdf) |

## 12. AI use

The student chose the project, designed the prompt that defined it, wrote the use-case (workload) and settings scripts (page size, phase length), and supplied the measured 122 ns local latency. Claude Code (Anthropic) built the simulator around them, wrote the run and analysis scripts and tests, ran the experiments and verification for both studies, and drafted this report and the README. The full note is in [AI-USE.md](../AI-USE.md): which tool did what, what was checked and how, and the limits of the AI's work.

The student also checked three results by hand against the tables: the break-even count ((2000 + 512) / (250 − 122) = 19.6 accesses), the all-local throughput (1000 / (20 + 122) ns = 7.04 M accesses/s) and the remote latency (250 + 64 / 32 = 252 ns).
