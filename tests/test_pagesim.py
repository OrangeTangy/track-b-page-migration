"""Correctness checks for the page-migration simulator (35 checks).

Each check compares a simulator run with an answer known in advance (a
closed form, a conservation law, or another run that must match exactly).
Run with `python tests/test_pagesim.py` or `python scripts/run.py test`.
Exits with status 1 if any check fails.
"""

import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from run import EXE, FVARIANTS, POLICIES, VARIANTS, build, sim  # noqa: E402


def main():
    if not EXE.exists():
        build()
    small = dict(accesses=400000, footprint_mib=64)
    checks = []

    def check(name, ok, detail=""):
        checks.append((name, ok))
        print(("PASS " if ok else "FAIL ") + name + (f"  ({detail})" if detail else ""))

    r = sim(policy="ideal", **small)
    check("all-local run sees exactly the local latency",
          r["local_fraction"] == 1 and abs(r["mean_ns"] - r["lat_local"]) < 1e-9)

    r = sim(policy="none", local_frac=0, **small)
    expect = r["lat_remote"] + 64 / r["link_gbs"]
    check("all-remote run sees remote latency + link occupancy",
          r["local_fraction"] == 0 and abs(r["mean_ns"] - expect) < 1e-9, f"{r['mean_ns']} vs {expect}")

    for f in (0.1, 0.5, 0.9):
        r = sim(workload="uniform", policy="none", local_frac=f, **small)
        hit = r["local_fraction"]
        expect = hit * r["lat_local"] + (1 - hit) * (r["lat_remote"] + 64 / r["link_gbs"])
        # First touch slightly favours pages that happen to be accessed more often, so the
        # hit rate is a little above f; the latency identity must hold exactly either way.
        check(f"uniform traffic, {f:.0%} local: hit rate near f, mean = hit x L + miss x R",
              abs(hit - f) < 0.03 and abs(r["mean_ns"] - expect) < 1e-3,
              f"local {hit:.3f}, mean {r['mean_ns']:.3f} vs {expect:.3f}")

    for pol in POLICIES:
        r = sim(workload="phase", **VARIANTS[pol], **small)
        total = r["accesses"] * (r["gap"] + r["mean_ns"])
        check(f"{pol}: time = accesses x (gap + mean latency)",
              abs(r["time_ns"] - total) / total < 1e-6)
        check(f"{pol}: migration bytes = (promotions + demotions) x page size",
              r["migration_bytes"] == (r["promotions"] + r["demotions"]) * r["page_kib"] * 1024)

    a = sim(workload="phase", policy="cost", seed=7, **small)
    b = sim(workload="phase", policy="cost", seed=7, **small)
    check("same seed gives an identical run", a == b)

    for w in ("stable", "phase"):
        n = sim(workload=w, policy="none", **small)
        o = sim(workload=w, policy="oracle", **small)
        check(f"{w}: oracle static placement hits local at least as often as first touch",
              o["local_fraction"] >= n["local_fraction"])

    r = sim(policy="cost", **small)
    copy = r["page_kib"] * 1024 / r["mig_gbs"]
    expect = (r["mig_overhead"] + copy) / (r["lat_remote"] - r["lat_local"])
    check("break-even access count matches N > C / (L_remote - L_local)",
          abs(r["break_even_accesses"] - expect) < 0.01, f"{expect:.2f} accesses")

    bad = subprocess.run([str(EXE), "--policy", "nonsense"], capture_output=True)
    check("an unknown policy name is rejected", bad.returncode == 2)

    # ---- follow-up additions
    for pol in ("count", "cost", "rate"):
        a = sim(workload="phase", policy=pol, **small)
        b = sim(workload="phase", policy=pol, sample=1, **small)
        check(f"{pol}: --sample 1 reproduces the unsampled run exactly", a == b)
    for name, opts in [("rate", dict(policy="rate")), ("window", dict(policy="window")),
                       ("cost sampled 1/16", dict(policy="cost", sample=16)),
                       ("rate sampled 1/16", dict(policy="rate", sample=16))]:
        r = sim(workload="phase", **opts, **small)
        total = r["accesses"] * (r["gap"] + r["mean_ns"])
        check(f"{name}: time and traffic conservation",
              abs(r["time_ns"] - total) / total < 1e-6 and
              r["migration_bytes"] == (r["promotions"] + r["demotions"]) * r["page_kib"] * 1024)
    o = sim(workload="stable", policy="oracle", **small)
    w = sim(workload="stable", policy="window", phase_len=small["accesses"], **small)
    check("per-phase oracle with one window equals the static oracle",
          (w["local_hits"], w["time_ns"], w["promotions"]) == (o["local_hits"], o["time_ns"], 0))
    # the small trace is shorter than one default phase, so use 4 phases of 100,000 accesses
    w = sim(workload="phase", phase_len=100000, **FVARIANTS["window_free"], **small)
    o = sim(workload="phase", phase_len=100000, policy="oracle", **small)
    check("per-phase oracle with free moves hits local more often than the static oracle (phase)",
          w["local_fraction"] > o["local_fraction"], f"{w['local_fraction']:.3f} vs {o['local_fraction']:.3f}")
    r = sim(workload="scan", policy="rate", **small)
    check("rate estimate reacts inside a 64-access burst (scan: > 90% local)",
          r["local_fraction"] > 0.9, f"{r['local_fraction']:.3f}")
    bad = subprocess.run([str(EXE), "--sample", "0"], capture_output=True)
    check("a zero sampling period is rejected", bad.returncode == 2)

    failed = [name for name, ok in checks if not ok]
    print(f"{len(checks) - len(failed)}/{len(checks)} checks passed")
    if failed:
        sys.exit(1)


if __name__ == "__main__":
    main()
