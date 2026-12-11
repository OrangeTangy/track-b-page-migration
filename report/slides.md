# When should pages move between fast and slow memory?

ECSE 4320/6320 Advanced Computer Systems · Track B research project

A simulator study of page migration between local DRAM and CXL-style memory

1,089 simulated runs · 35 correctness checks · predictions committed before the follow-up

---

## The question

- New servers pair a **small, fast local DRAM** with a **large, slower CXL memory** (about 2x the latency).
- The OS can **move** a busy page to fast memory, but every move costs time: a copy over the link, a page-table update and a TLB shootdown.
- Class rule (Thread 1-3-2, p. 4): move a page only if

  `N × (L_remote − L_local) > C_migration`

- With our defaults, a page must be used **about 20 more times** to repay one move: (2,000 + 512) / (250 − 122) = 19.6.
- **When does moving pay off, when does it hurt, and what is a good rule?**

---

## What I built

![](../figures/system-diagram.svg)

---

## What I compared

| Policies | Workloads (each isolates one behaviour) |
|---|---|
| Never move (baseline) | **stable:** the same pages stay hot |
| Move on every slow access | **phase:** hot set changes every 500 K accesses (main case) |
| Move after 4 / 16 uses | **uniform:** no page is hotter than another |
| **Cost-aware** (class formula) | **scan:** one pass through memory |
| Static oracle, all-local (bounds) | |

- Only measured input: **122 ns** local latency (our Ryzen, class project 2). Every other cost is swept.
- Checked against closed-form answers: all-local = 122 ns exactly, all-remote = 252 ns exactly, time and traffic conservation.

---

## Main result

![](../figures/main-throughput.svg)

- **Moving eagerly is a disaster:** 0.27x on phase, 0.07x on uniform.
- On phase: count 16 1.23x, cost-aware 1.20x, static oracle 1.34x.

---

## More fast-memory hits ≠ faster

| Phase workload | Local hits | Pages moved | Speedup |
|---|---:|---:|---:|
| Move after 4 uses | **80%** | 35,520 | 1.12x |
| Cost-aware | 65% | 1,548 | **1.20x** |

- The cost-aware rule served fewer accesses locally but made **23x fewer moves**, so it was faster.
- **The cost of moving matters as much as where pages end up.**

---

## The tuned rule is fragile

![](../figures/sweep-mig_overhead.svg)

- With 32 µs moves or 64 KiB pages, the count rules fall to **0.31-0.35x**.
- The cost-aware rule never fell below never-moving at any sweep point.

---

## Where migration hurts

1. No locality (uniform): count 4 at 0.41x
2. Eager promotion: 0.20-0.27x
3. Expensive moves or big pages: down to 0.31x
4. Short-lived hot sets: count 4 at 0.72x
5. Streams, for my own rule: cost-aware at 0.86x

**Every case is one where the expected N never arrived before the page cooled down.**

---

## Follow-up: predictions first, then runs

Nine predictions committed to git **before** any follow-up run: 5 held, 4 failed, all reported.

- **Rate-aware rule:** estimates N from how quickly the last 4 accesses arrived.
  - Fixes streams: **0.86x → 1.23x**. Fastest on phase: **1.24x**.
  - But loses the safety property: **0.91x** with short phases and **0.86x** with 2 MiB pages.
- **Sampled counts:** a threshold T breaks when the sampling period S ≈ T (count 16: 1.23x → 0.99x at S = 16).

---

## Knowing the future is not enough

![](../figures/followup-main.svg)

- A per-phase oracle that pays for its moves: **1.27x**, *below* the static oracle (1.34x).
- With free moves: **1.47x**. About half of the possible gain is lost to the cost of moving itself.

---

## Takeaways

- **Safe:** weigh the cost of a move against its benefit. The cost-aware rule was never below never-moving.
- **Fast:** react to the access rate, but only with a bounded estimate of how long a page stays hot.
- **Limits:** synthetic traces, one access at a time, estimated costs (all swept).
- **Next:** real program traces, overlapping misses, learning the horizon online.

`python scripts/run.py all` rebuilds, tests and regenerates every number and figure. Repository: github.com/OrangeTangy/track-b-page-migration
