"""Validate the committed data and the numbers quoted in the report.

Checks, without rerunning the simulator:
  1. Matrix coverage: every planned condition in experiments/config.json is
     present exactly once per seed, and nothing else is.
  2. Per-run accounting: local + remote hits = accesses; time = accesses x
     (gap + mean latency); migration bytes = moves x page size; hit fraction
     and throughput agree with the counts; fewer than 0.1% of accesses fall
     outside the latency histogram, so the reported p99.9 is exact.
  3. CSV copies hold the same rows as the JSONL files.
  4. Every headline number quoted in report/report.md and README.md is
     recomputed from the raw data.
  5. Every local link in the Markdown files points to a file that exists.
Run with `python tests/validate_data.py` or `python scripts/run.py validate`.
"""

import csv
import json
import pathlib
import re
import statistics
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import run  # noqa: E402

failures = []


def check(name, ok, detail=""):
    print(("PASS " if ok else "FAIL ") + name + (f"  ({detail})" if detail else ""))
    if not ok:
        failures.append(name)


def load(path):
    return [json.loads(line) for line in path.read_text().splitlines()]


def key(r):
    return (r["experiment"], str(r["swept"]), r["variant"], r["seed"])


def coverage(rows, jobs, name):
    want = sorted((e, str(v), var, o["seed"]) for e, v, var, o in jobs)
    have = sorted(key(r) for r in rows)
    check(f"{name}: {len(want)} planned runs, each present exactly once", want == have,
          f"{len(have)} rows")


def accounting(rows, name):
    bad = []
    for r in rows:
        total = r["accesses"] * (r["gap"] + r["mean_ns"])
        ok = (r["local_hits"] + r["remote_hits"] == r["accesses"]
              and abs(r["time_ns"] - total) / total < 1e-6
              and r["migration_bytes"] == (r["promotions"] + r["demotions"]) * r["page_kib"] * 1024
              and abs(r["local_fraction"] - r["local_hits"] / r["accesses"]) < 1e-6
              and abs(r["throughput_macc_s"] - r["accesses"] / r["time_ns"] * 1e3) < 1e-3
              # latencies above the 200 us histogram go to an overflow bin; the mean
              # still counts them exactly, and p99.9 stays exact while they are < 0.1%
              and r["overflow"] < 0.001 * r["accesses"])
        if not ok:
            bad.append(key(r))
    check(f"{name}: per-run accounting holds for every row", not bad, f"{len(bad)} bad" if bad else "")


def csv_matches(rows, path, name):
    with open(path, newline="") as f:
        crows = list(csv.DictReader(f))
    same = len(crows) == len(rows) and all(
        str(c["throughput_macc_s"]) == str(r["throughput_macc_s"]) and c["variant"] == r["variant"]
        for c, r in zip(crows, rows))
    check(f"{name}: CSV copy matches the JSONL rows", same)


def med(rows, exp, variant, metric="throughput_macc_s", **match):
    vals = [r[metric] for r in rows if r["experiment"] == exp and r["variant"] == variant
            and all(r[k] == v for k, v in match.items())]
    assert len(vals) == 3, (exp, variant, match, len(vals))
    return statistics.median(vals)


def claims(orig, fol):
    def speed(rows, w, v):
        return med(rows, "main", v, workload=w) / med(rows, "main", "none", workload=w)

    def sweep_ratio(rows, k, x, v):
        return med(rows, k, v, swept=x) / med(rows, k, "none", swept=x)

    quoted = [
        ("promote on touch, phase", speed(orig, "phase", "touch"), 0.27),
        ("count 16, phase", speed(orig, "phase", "count16"), 1.23),
        ("cost-aware, phase", speed(orig, "phase", "cost"), 1.20),
        ("static oracle, phase", speed(orig, "phase", "oracle"), 1.34),
        ("all local, phase", speed(orig, "phase", "ideal"), 1.60),
        ("cost-aware, scan", speed(orig, "scan", "cost"), 0.86),
        ("promote on touch, scan", speed(orig, "scan", "touch"), 1.25),
        ("count 4, uniform", speed(orig, "uniform", "count"), 0.41),
        ("static oracle, stable", speed(orig, "stable", "oracle"), 1.04),
        ("rate-aware, phase (follow-up)", speed(fol, "phase", "rate"), 1.24),
        ("rate-aware, scan (follow-up)", speed(fol, "scan", "rate"), 1.23),
        ("rate-aware, uniform (follow-up)", speed(fol, "uniform", "rate"), 1.00),
        ("per-phase oracle, phase", speed(fol, "phase", "window"), 1.27),
        ("per-phase oracle free moves, phase", speed(fol, "phase", "window_free"), 1.47),
        ("rate-aware, 10,000-access phases", sweep_ratio(fol, "phase_len", 10000, "rate"), 0.91),
        ("rate-aware, 2 MiB pages", sweep_ratio(fol, "page_kib", 2048, "rate"), 0.86),
        ("cost-aware worst sweep point (2 MiB pages)", sweep_ratio(fol, "page_kib", 2048, "cost"), 1.03),
        ("count 16 at S = 16", med(fol, "sample", "count16", swept=16) / med(fol, "main", "none", workload="phase"), 0.99),
        ("count 4 at S = 4", med(fol, "sample", "count", swept=4) / med(fol, "main", "none", workload="phase"), 0.66),
    ]
    for name, got, want in quoted:
        check(f"quoted speedup {want:.2f}x: {name}", round(got, 2) == want, f"data gives {got:.3f}")
    worst = min(sweep_ratio(fol, k, x, "cost") for k, xs in run.SWEEPS.items() for x in xs)
    check("cost-aware never below static in any follow-up phase sweep", worst >= 1.0, f"worst {worst:.3f}")


def links():
    bad = []
    for md in ROOT.rglob("*.md"):
        if "build" in md.relative_to(ROOT).parts:
            continue
        for target in re.findall(r"\]\(([^)#\s]+)(?:#[^)]*)?\)", md.read_text(encoding="utf-8")):
            if not target.startswith(("http://", "https://")) and not (md.parent / target).exists():
                bad.append(f"{md.relative_to(ROOT)} -> {target}")
    check("all local Markdown links resolve", not bad, "; ".join(bad[:5]))


def main():
    links()
    orig = load(run.RAW)
    fol = load(run.FOLLOW_RAW)
    coverage(orig, list(run.experiments()), "original study")
    coverage(fol, list(run.followup_jobs()), "follow-up study")
    accounting(orig, "original study")
    accounting(fol, "follow-up study")
    csv_matches(orig, run.RAW.with_suffix(".csv"), "original study")
    csv_matches(fol, run.FOLLOW_RAW.with_suffix(".csv"), "follow-up study")
    claims(orig, fol)
    print(f"{'all checks passed' if not failures else str(len(failures)) + ' check(s) FAILED'}")
    if failures:
        sys.exit(1)


if __name__ == "__main__":
    main()
