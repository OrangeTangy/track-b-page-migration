"""Build, test, run and analyze the page-migration simulator.

    python scripts/run.py build      compile src/pagesim.c
    python scripts/run.py test       correctness checks against closed-form answers
    python scripts/run.py collect    run every experiment, write data/raw.jsonl
    python scripts/run.py analyze    tables (results/RESULTS.md) and figures (figures/*.svg)
    python scripts/run.py followup   follow-up study: data/followup.jsonl, results/FOLLOWUP.md
    python scripts/run.py all        all of the above
"""

import itertools
import json
import os
import pathlib
import statistics
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor

HERE = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE / "scripts"))
import charts  # noqa: E402  (dependency-free SVG plotter, scripts/charts.py)

EXE = HERE / "build" / ("pagesim.exe" if os.name == "nt" else "pagesim")
RAW = HERE / "data" / "raw.jsonl"
SEEDS = [1, 2, 3]
# Each variant is a policy plus any non-default settings.
VARIANTS = {
    "none": dict(policy="none"),
    "oracle": dict(policy="oracle"),
    "touch": dict(policy="touch"),
    "count": dict(policy="count"),
    "count16": dict(policy="count", threshold=16),
    "cost": dict(policy="cost"),
    "ideal": dict(policy="ideal"),
}
POLICIES = list(VARIANTS)
DYNAMIC = ["none", "oracle", "count", "count16", "cost"]
LABEL = {
    "none": "static (first touch)",
    "oracle": "static oracle",
    "touch": "promote on touch",
    "count": "access count (threshold 4)",
    "count16": "access count (threshold 16)",
    "cost": "cost-aware",
    "ideal": "all local (bound)",
}
# Follow-up study (docs/followup-plan.md). The original study above is unchanged.
FOLLOW_RAW = HERE / "data" / "followup.jsonl"
FVARIANTS = {
    "none": dict(policy="none"),
    "oracle": dict(policy="oracle"),
    "window": dict(policy="window"),
    # Added after the per-phase oracle lost to the static one (not in the plan):
    # the same oracle with free, instant moves, to separate knowing from paying.
    "window_free": dict(policy="window", mig_overhead=0, mig_gbs=1000000),
    "count16": dict(policy="count", threshold=16),
    "cost": dict(policy="cost"),
    "rate": dict(policy="rate"),
}
FLABEL = dict(LABEL, window="per-phase oracle", window_free="per-phase oracle, free moves (bound)",
              rate="rate-aware cost (new)")
FMAIN = ["none", "oracle", "window", "window_free", "count16", "cost", "rate"]
FSWEEP = ["none", "oracle", "window", "count16", "cost", "rate"]
FSAMPLE = ["count", "count16", "cost", "rate"]
SAMPLES = [1, 4, 16, 64, 256]
SWEEPS = {
    "local_frac": [0.0625, 0.125, 0.25, 0.5, 0.75],
    "lat_remote": [170, 250, 400, 600],
    "mig_overhead": [500, 2000, 8000, 32000],
    "mig_gbs": [1, 2, 8, 32],
    "phase_len": [10000, 50000, 200000, 500000, 2000000],
    "page_kib": [4, 64, 2048],
}
METRICS = ["throughput_macc_s", "local_fraction", "promotions", "migration_bytes",
           "mean_ns", "p95_ns", "p99_ns", "p999_ns", "link_util"]


def sim(**opts):
    args = [str(EXE)]
    for key, value in opts.items():
        args += ["--" + key.replace("_", "-"), str(value)]
    out = subprocess.run(args, capture_output=True, text=True)
    if out.returncode != 0:
        raise RuntimeError(f"pagesim failed ({out.returncode}): {out.stderr.strip()} {opts}")
    return json.loads(out.stdout)


def build():
    (HERE / "build").mkdir(exist_ok=True)
    cmd = ["gcc", "-std=c11", "-O2", "-Wall", "-Wextra", "-Werror",
           "-o", str(EXE), str(HERE / "src" / "pagesim.c"), "-lm"]
    subprocess.run(cmd, check=True)
    print("built", EXE.name)


# ---------------------------------------------------------------- tests

def test():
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


# ---------------------------------------------------------------- experiments

def experiments():
    """Yield (experiment, swept value, variant, options) for every run."""
    for w, var, seed in itertools.product(["stable", "phase", "uniform", "scan"], POLICIES, SEEDS):
        yield "main", w, var, dict(workload=w, seed=seed, **VARIANTS[var])

    sweeps = {
        "local_frac": [0.0625, 0.125, 0.25, 0.5, 0.75],
        "lat_remote": [170, 250, 400, 600],
        "mig_overhead": [500, 2000, 8000, 32000],
        "mig_gbs": [1, 2, 8, 32],
        "phase_len": [10000, 50000, 200000, 500000, 2000000],
        "page_kib": [4, 64, 2048],
    }
    for key, values in sweeps.items():
        for v, var, seed in itertools.product(values, DYNAMIC, SEEDS):
            yield key, v, var, dict(workload="phase", seed=seed, **VARIANTS[var], **{key: v})

    for v, seed in itertools.product([1, 2, 4, 8, 16, 32], SEEDS):
        yield "threshold", v, "count", dict(workload="phase", policy="count", seed=seed, threshold=v)
    for v, seed in itertools.product([0.25, 0.5, 1, 1.5, 3, 6], SEEDS):
        yield "hysteresis", v, "cost", dict(workload="phase", policy="cost", seed=seed, hysteresis=v)


def collect():
    jobs = list(experiments())
    print(f"{len(jobs)} runs")

    def one(job):
        exp, value, var, opts = job
        row = sim(**opts)
        row["experiment"], row["swept"], row["variant"] = exp, value, var
        return row

    with ThreadPoolExecutor(max_workers=max(1, (os.cpu_count() or 2) - 1)) as pool:
        rows = list(pool.map(one, jobs))
    RAW.parent.mkdir(exist_ok=True)
    RAW.write_text("".join(json.dumps(r, sort_keys=True) + "\n" for r in rows))
    print("wrote", RAW.relative_to(HERE), len(rows), "rows")


# ---------------------------------------------------------------- analysis

def load():
    return [json.loads(line) for line in RAW.read_text().splitlines()]


def group(rows, exp, keys):
    out = {}
    for r in rows:
        if r["experiment"] == exp:
            out.setdefault(tuple(r[k] for k in keys), []).append(r)
    return out


def med(rs, m):
    return statistics.median(r[m] for r in rs)


def spread(rs, m):
    vals = [r[m] for r in rs]
    return statistics.median(vals), min(vals), max(vals)


def fmt(x, digits=2):
    return f"{x:,.{digits}f}"


def analyze():
    rows = load()
    out = []
    main = group(rows, "main", ["workload", "variant"])

    out.append("# Results (generated by `scripts/run.py analyze`)\n")
    out.append("Medians over 3 seeds; [min-max] across seeds. Throughput is million accesses per "
               "second of simulated time; speedup is against static first-touch placement.\n")
    for w in ["stable", "phase", "uniform", "scan"]:
        base = med(main[(w, "none")], "throughput_macc_s")
        out.append(f"\n## Workload: {w}\n")
        out.append("| Policy | Throughput (M acc/s) | Speedup | Local hits | Pages promoted | "
                   "Migration traffic (MiB) | Mean ns | p95 ns | p99 ns | p99.9 ns | Link busy |")
        out.append("|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|")
        for pol in POLICIES:
            rs = main[(w, pol)]
            t, lo, hi = spread(rs, "throughput_macc_s")
            out.append(
                f"| {LABEL[pol]} | {fmt(t, 3)} [{fmt(lo, 3)}-{fmt(hi, 3)}] | {t / base:.2f}x | "
                f"{med(rs, 'local_fraction'):.1%} | {med(rs, 'promotions'):,.0f} | "
                f"{med(rs, 'migration_bytes') / 2**20:,.0f} | {med(rs, 'mean_ns'):.0f} | "
                f"{med(rs, 'p95_ns'):.0f} | {med(rs, 'p99_ns'):.0f} | {med(rs, 'p999_ns'):.0f} | "
                f"{med(rs, 'link_util'):.1%} |")

    sweep_info = {
        "local_frac": ("Local capacity as a fraction of the footprint", False),
        "lat_remote": ("Remote latency (ns)", False),
        "mig_overhead": ("Software cost per migration (ns)", True),
        "mig_gbs": ("Migration copy bandwidth (GB/s)", True),
        "phase_len": ("Accesses per phase (how long a hot set lasts)", True),
        "page_kib": ("Page size (KiB)", True),
    }
    for key, (xlabel, logx) in sweep_info.items():
        g = group(rows, key, ["swept", "variant"])
        values = sorted({k[0] for k in g})
        out.append(f"\n## Sensitivity: {xlabel} (phase workload)\n")
        out.append("| " + xlabel + " | " + " | ".join(LABEL[p] for p in DYNAMIC)
                   + " | Pages promoted (count 4 / count 16 / cost) |")
        out.append("|---:|" + "---:|" * (len(DYNAMIC) + 1))
        for v in values:
            cells = []
            for pol in DYNAMIC:
                cells.append(fmt(med(g[(v, pol)], "throughput_macc_s"), 3))
            promo = " / ".join(f"{med(g[(v, p)], 'promotions'):,.0f}" for p in ["count", "count16", "cost"])
            out.append(f"| {v:g} | " + " | ".join(cells) + f" | {promo} |")
        series = []
        for pol in DYNAMIC:
            pts = []
            for v in values:
                m, lo, hi = spread(g[(v, pol)], "throughput_macc_s")
                pts.append((v, m, lo, hi))
            series.append((LABEL[pol], pts))
        charts.plot(HERE / "figures" / f"sweep-{key}.svg", f"Throughput vs {xlabel.lower()}",
                    xlabel, "Throughput (million accesses / s)", series, logx=logx,
                    subtitle="Simulated, phase workload | medians of 3 seeds; whiskers = seed min-max")

    for key, pol, xlabel in [("threshold", "count", "Promotion threshold (decayed accesses)"),
                             ("hysteresis", "cost", "Required benefit / cost ratio")]:
        g = group(rows, key, ["swept"])
        values = sorted(k[0] for k in g)
        name = {"count": "access count", "cost": "cost-aware"}[pol]
        out.append(f"\n## Tuning: {xlabel} ({name}, phase workload)\n")
        out.append("| " + xlabel + " | Throughput | Pages promoted | Local hits | p99.9 ns |")
        out.append("|---:|---:|---:|---:|---:|")
        pts = []
        for v in values:
            rs = g[(v,)]
            m, lo, hi = spread(rs, "throughput_macc_s")
            pts.append((v, m, lo, hi))
            out.append(f"| {v:g} | {fmt(m, 3)} | {med(rs, 'promotions'):,.0f} | "
                       f"{med(rs, 'local_fraction'):.1%} | {med(rs, 'p999_ns'):.0f} |")
        charts.plot(HERE / "figures" / f"tune-{key}.svg", f"{name}: throughput vs {xlabel.lower()}",
                    xlabel, "Throughput (million accesses / s)", [(name, pts)], logx=True,
                    subtitle="Simulated, phase workload | medians of 3 seeds; whiskers = seed min-max")

    # main comparison as grouped points: x = policy index
    series = []
    for w in ["stable", "phase", "uniform", "scan"]:
        pts = []
        for i, pol in enumerate(POLICIES):
            m, lo, hi = spread(main[(w, pol)], "throughput_macc_s")
            pts.append((i + 1, m, lo, hi))
        series.append((w, pts))
    charts.plot(HERE / "figures" / "main-throughput.svg", "Throughput by policy and workload",
                "Policy: " + ", ".join(f"{i + 1}={LABEL[p]}" for i, p in enumerate(POLICIES)),
                "Throughput (million accesses / s)", series,
                subtitle="Simulated | medians of 3 seeds; whiskers = seed min-max",
                points_only=tuple(["stable", "phase", "uniform", "scan"]))

    (HERE / "results").mkdir(exist_ok=True)
    (HERE / "results" / "RESULTS.md").write_text("\n".join(out) + "\n", encoding="utf-8")
    print("wrote results/RESULTS.md and figures/")


# ---------------------------------------------------------------- follow-up study

def followup_jobs():
    for w, var, seed in itertools.product(["stable", "phase", "uniform", "scan"], FMAIN, SEEDS):
        yield "main", w, var, dict(workload=w, seed=seed, **FVARIANTS[var])
    for key, values in SWEEPS.items():
        for v, var, seed in itertools.product(values, FSWEEP, SEEDS):
            yield key, v, var, dict(workload="phase", seed=seed, **FVARIANTS[var], **{key: v})
    for s, var, seed in itertools.product(SAMPLES, FSAMPLE, SEEDS):
        opts = dict(VARIANTS[var]) if var in VARIANTS else dict(FVARIANTS[var])
        yield "sample", s, var, dict(workload="phase", seed=seed, sample=s, **opts)


def run_jobs(jobs, path):
    print(f"{len(jobs)} runs")

    def one(job):
        exp, value, var, opts = job
        row = sim(**opts)
        row["experiment"], row["swept"], row["variant"] = exp, value, var
        return row

    with ThreadPoolExecutor(max_workers=max(1, (os.cpu_count() or 2) - 1)) as pool:
        rows = list(pool.map(one, jobs))
    path.parent.mkdir(exist_ok=True)
    path.write_text("".join(json.dumps(r, sort_keys=True) + "\n" for r in rows))
    print("wrote", path.relative_to(HERE), len(rows), "rows")


def followup():
    run_jobs(list(followup_jobs()), FOLLOW_RAW)
    rows = [json.loads(line) for line in FOLLOW_RAW.read_text().splitlines()]
    out = ["# Follow-up results (generated by `scripts/run.py followup`)\n",
           "Plan and predictions, written before these runs: [docs/followup-plan.md](../docs/followup-plan.md). "
           "Medians over 3 seeds; [min-max] across seeds. Throughput is million accesses per second of "
           "simulated time; speedup is against static first-touch placement.\n"]
    main = group(rows, "main", ["workload", "variant"])
    for w in ["stable", "phase", "uniform", "scan"]:
        base = med(main[(w, "none")], "throughput_macc_s")
        out.append(f"\n## Workload: {w}\n")
        out.append("| Policy | Throughput (M acc/s) | Speedup | Local hits | Pages promoted | "
                   "Migration traffic (MiB) | Mean ns | p99 ns | p99.9 ns |")
        out.append("|---|---:|---:|---:|---:|---:|---:|---:|---:|")
        for var in FMAIN:
            rs = main[(w, var)]
            t, lo, hi = spread(rs, "throughput_macc_s")
            out.append(f"| {FLABEL[var]} | {fmt(t, 3)} [{fmt(lo, 3)}-{fmt(hi, 3)}] | {t / base:.2f}x | "
                       f"{med(rs, 'local_fraction'):.1%} | {med(rs, 'promotions'):,.0f} | "
                       f"{med(rs, 'migration_bytes') / 2**20:,.0f} | {med(rs, 'mean_ns'):.0f} | "
                       f"{med(rs, 'p99_ns'):.0f} | {med(rs, 'p999_ns'):.0f} |")

    series = []
    for w in ["stable", "phase", "uniform", "scan"]:
        series.append((w, [(i + 1, *spread(main[(w, v)], "throughput_macc_s")) for i, v in enumerate(FMAIN)]))
    charts.plot(HERE / "figures" / "followup-main.svg", "Follow-up: throughput by policy and workload",
                "Policy: " + ", ".join(f"{i + 1}={FLABEL[v]}" for i, v in enumerate(FMAIN)),
                "Throughput (million accesses / s)", series,
                subtitle="Simulated | medians of 3 seeds; whiskers = seed min-max",
                points_only=tuple(["stable", "phase", "uniform", "scan"]))

    info = {
        "local_frac": ("Local capacity as a fraction of the footprint", False),
        "lat_remote": ("Remote latency (ns)", False),
        "mig_overhead": ("Software cost per migration (ns)", True),
        "mig_gbs": ("Migration copy bandwidth (GB/s)", True),
        "phase_len": ("Accesses per phase (how long a hot set lasts)", True),
        "page_kib": ("Page size (KiB)", True),
    }
    worst = {}
    for key, (xlabel, logx) in info.items():
        g = group(rows, key, ["swept", "variant"])
        values = sorted({k[0] for k in g})
        out.append(f"\n## Sensitivity: {xlabel} (phase workload)\n")
        out.append("| " + xlabel + " | " + " | ".join(FLABEL[v] for v in FSWEEP) + " | rate vs static |")
        out.append("|---:|" + "---:|" * (len(FSWEEP) + 1))
        for v in values:
            cells = [fmt(med(g[(v, var)], "throughput_macc_s"), 3) for var in FSWEEP]
            ratio = med(g[(v, "rate")], "throughput_macc_s") / med(g[(v, "none")], "throughput_macc_s")
            for var in ("cost", "rate"):
                r = med(g[(v, var)], "throughput_macc_s") / med(g[(v, "none")], "throughput_macc_s")
                worst[var] = min(worst.get(var, (9, None)), (r, f"{key}={v:g}"))
            out.append(f"| {v:g} | " + " | ".join(cells) + f" | {ratio:.2f}x |")
        charts.plot(HERE / "figures" / f"followup-sweep-{key}.svg", f"Follow-up: throughput vs {xlabel.lower()}",
                    xlabel, "Throughput (million accesses / s)",
                    [(FLABEL[var], [(v, *spread(g[(v, var)], "throughput_macc_s")) for v in values])
                     for var in FSWEEP], logx=logx,
                    subtitle="Simulated, phase workload | medians of 3 seeds; whiskers = seed min-max")
    out.append("\nWorst ratio to static across all sweep points: " + ", ".join(
        f"{FLABEL[v]} {r:.2f}x ({where})" for v, (r, where) in worst.items()) + ".\n")

    g = group(rows, "sample", ["swept", "variant"])
    base = med(main[("phase", "none")], "throughput_macc_s")
    out.append("\n## Sampled access counts (phase workload)\n")
    out.append(f"Each access is seen with probability 1/S. Static first touch runs at {fmt(base, 3)} "
               "and does not depend on S.\n")
    out.append("| S | " + " | ".join(f"{LABEL.get(v, FLABEL.get(v))}" for v in FSAMPLE) +
               " | Pages promoted (" + " / ".join(FSAMPLE) + ") |")
    out.append("|---:|" + "---:|" * (len(FSAMPLE) + 1))
    for sv in SAMPLES:
        cells = [f"{fmt(med(g[(sv, v)], 'throughput_macc_s'), 3)} ({med(g[(sv, v)], 'throughput_macc_s') / base:.2f}x)"
                 for v in FSAMPLE]
        promo = " / ".join(f"{med(g[(sv, v)], 'promotions'):,.0f}" for v in FSAMPLE)
        out.append(f"| {sv} | " + " | ".join(cells) + f" | {promo} |")
    series = [(FLABEL.get(v, LABEL.get(v)), [(sv, *spread(g[(sv, v)], "throughput_macc_s")) for sv in SAMPLES])
              for v in FSAMPLE]
    series.append(("static (first touch)", [(sv, base, base, base) for sv in SAMPLES]))
    charts.plot(HERE / "figures" / "followup-sample.svg", "Follow-up: throughput vs sampling period",
                "Sampling period S (policy sees 1 access in S)", "Throughput (million accesses / s)",
                series, logx=True,
                subtitle="Simulated, phase workload | medians of 3 seeds; whiskers = seed min-max")

    (HERE / "results" / "FOLLOWUP.md").write_text("\n".join(out) + "\n", encoding="utf-8")
    print("wrote results/FOLLOWUP.md and figures/followup-*.svg")


if __name__ == "__main__":
    step = sys.argv[1] if len(sys.argv) > 1 else "all"
    steps = {"build": [build], "test": [test], "collect": [collect], "analyze": [analyze],
             "followup": [followup], "all": [build, test, collect, analyze, followup]}
    if step not in steps:
        sys.exit(__doc__)
    for fn in steps[step]:
        fn()
