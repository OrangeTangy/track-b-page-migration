"""Build, test, run and analyze the page-migration simulator.

    python scripts/run.py build      compile src/pagesim.c
    python scripts/run.py test       correctness checks against closed-form answers
    python scripts/run.py collect    run every experiment, write data/raw.jsonl
    python scripts/run.py analyze    tables (results/RESULTS.md) and figures (figures/*.svg)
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


if __name__ == "__main__":
    step = sys.argv[1] if len(sys.argv) > 1 else "all"
    steps = {"build": [build], "test": [test], "collect": [collect], "analyze": [analyze],
             "all": [build, test, collect, analyze]}
    if step not in steps:
        sys.exit(__doc__)
    for fn in steps[step]:
        fn()
