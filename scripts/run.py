"""Build, test, run and analyze the page-migration simulator.

    python scripts/run.py build      compile src/pagesim.c
    python scripts/run.py test       correctness checks (tests/test_pagesim.py)
    python scripts/run.py validate   check the committed data (tests/validate_data.py)
    python scripts/run.py collect    run every experiment, write data/raw.jsonl
    python scripts/run.py analyze    tables (results/RESULTS.md) and figures (figures/*.svg)
    python scripts/run.py followup   follow-up study: data/followup.jsonl, results/FOLLOWUP.md
    python scripts/run.py all        build, test, collect, analyze, followup, validate

The experiment matrix (seeds, sweeps, sampling periods) is in experiments/config.json.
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
CONFIG = json.loads((HERE / "experiments" / "config.json").read_text())
SEEDS = CONFIG["seeds"]
WORKLOADS = CONFIG["workloads"]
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
SAMPLES = CONFIG["followup_sampling_periods"]
SWEEPS = CONFIG["sweeps_on_phase"]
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
    sys.path.insert(0, str(HERE / "tests"))
    import test_pagesim
    test_pagesim.main()


def validate():
    sys.path.insert(0, str(HERE / "tests"))
    import validate_data
    validate_data.main()


# ---------------------------------------------------------------- experiments

def experiments():
    """Yield (experiment, swept value, variant, options) for every run."""
    for w, var, seed in itertools.product(WORKLOADS, POLICIES, SEEDS):
        yield "main", w, var, dict(workload=w, seed=seed, **VARIANTS[var])

    for key, values in SWEEPS.items():
        for v, var, seed in itertools.product(values, DYNAMIC, SEEDS):
            yield key, v, var, dict(workload="phase", seed=seed, **VARIANTS[var], **{key: v})

    for v, seed in itertools.product(CONFIG["tuning_on_phase"]["threshold"], SEEDS):
        yield "threshold", v, "count", dict(workload="phase", policy="count", seed=seed, threshold=v)
    for v, seed in itertools.product(CONFIG["tuning_on_phase"]["hysteresis"], SEEDS):
        yield "hysteresis", v, "cost", dict(workload="phase", policy="cost", seed=seed, hysteresis=v)


def write_csv(rows, path):
    """Same rows as the JSONL file, one column per key, for spreadsheets."""
    import csv
    keys = sorted({k for r in rows for k in r})
    with open(path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=keys, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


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
    write_csv(rows, RAW.with_suffix(".csv"))
    print("wrote", RAW.relative_to(HERE), len(rows), "rows (+ .csv)")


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
    for w in WORKLOADS:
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

    # main comparison: one row per policy, speedup over static per workload
    series = []
    for w in WORKLOADS:
        base = med(main[(w, "none")], "throughput_macc_s")
        series.append((w, [tuple(v / base for v in spread(main[(w, pol)], "throughput_macc_s"))
                           for pol in POLICIES]))
    charts.dotplot(HERE / "figures" / "main-throughput.svg", "Speedup over never moving, by policy and workload",
                   "Simulated | medians of 3 seeds; whiskers = seed min-max; log scale",
                   "Speedup over static first-touch placement (left of the dashed line = slower than never moving)",
                   [LABEL[p] for p in POLICIES], series, ref_label="never move (1x)")

    (HERE / "results").mkdir(exist_ok=True)
    (HERE / "results" / "RESULTS.md").write_text("\n".join(out) + "\n", encoding="utf-8")
    print("wrote results/RESULTS.md and figures/")


# ---------------------------------------------------------------- follow-up study

def followup_jobs():
    for w, var, seed in itertools.product(WORKLOADS, FMAIN, SEEDS):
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
    write_csv(rows, path.with_suffix(".csv"))
    print("wrote", path.relative_to(HERE), len(rows), "rows (+ .csv)")


def followup():
    run_jobs(list(followup_jobs()), FOLLOW_RAW)
    rows = [json.loads(line) for line in FOLLOW_RAW.read_text().splitlines()]
    out = ["# Follow-up results (generated by `scripts/run.py followup`)\n",
           "Plan and predictions, written before these runs: [docs/followup-plan.md](../docs/followup-plan.md). "
           "Medians over 3 seeds; [min-max] across seeds. Throughput is million accesses per second of "
           "simulated time; speedup is against static first-touch placement.\n"]
    main = group(rows, "main", ["workload", "variant"])
    for w in WORKLOADS:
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
    for w in WORKLOADS:
        base = med(main[(w, "none")], "throughput_macc_s")
        series.append((w, [tuple(x / base for x in spread(main[(w, v)], "throughput_macc_s")) for v in FMAIN]))
    charts.dotplot(HERE / "figures" / "followup-main.svg", "Follow-up: speedup over never moving, by policy and workload",
                   "Simulated | medians of 3 seeds; whiskers = seed min-max; log scale",
                   "Speedup over static first-touch placement (left of the dashed line = slower than never moving)",
                   [FLABEL[v] for v in FMAIN], series, ref_label="never move (1x)")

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
             "followup": [followup], "validate": [validate],
             "all": [build, test, collect, analyze, followup, validate]}
    if step not in steps:
        sys.exit(__doc__)
    for fn in steps[step]:
        fn()
