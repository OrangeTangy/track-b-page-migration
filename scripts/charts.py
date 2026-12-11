"""Dependency-free SVG scientific plots with explicit min/max whiskers."""

import math, html, pathlib


def tick_label(x):
    """Readable tick text: 2,000 not 2e+03; 0.0625 stays as is."""
    if abs(x) >= 1 and abs(x - round(x)) < 1e-9:
        return f"{int(round(x)):,}"
    if abs(x) >= 1:
        return f"{x:.3g}"
    return f"{x:g}"


def nice_step(span, n=5):
    """Step from 1, 2, 2.5, 5 x 10^k giving about n intervals over span."""
    raw = span / n
    mag = 10 ** math.floor(math.log10(raw))
    for m in (1, 2, 2.5, 5, 10):
        if raw <= m * mag:
            return m * mag
    return 10 * mag


def plot(
    path,
    title,
    xlabel,
    ylabel,
    series,
    logx=False,
    notes="",
    vlines=(),
    subtitle="Measured Windows results | medians; whiskers = trial min-max, not confidence intervals",
    logy=False,
    points_only=(),
):
    # Series: (label, [(x,median,min,max), ...]); order is preserved for parametric curves.
    # logy uses log10 with decade ticks; series named in points_only are drawn as markers without a connecting line.
    allp = [p for _, ps in series for p in ps]
    tx = lambda x: math.log2(x) if logx else x
    lo = min(tx(p[0]) for p in allp)
    hi = max(tx(p[0]) for p in allp)
    hi = hi if hi > lo else lo + 1
    X = lambda x: 90 + 690 * (tx(x) - lo) / (hi - lo)
    if logy:
        ylo = math.floor(math.log10(min(p[2] for p in allp)))
        yhi = math.ceil(math.log10(max(p[3] for p in allp)))
        Y = lambda y: 440 - 330 * (math.log10(y) - ylo) / (yhi - ylo)
        yticks = [10**k for k in range(ylo, yhi + 1)]
    else:
        top = max(p[3] for p in allp) * 1.05 or 1
        step = nice_step(top)
        ymax = step * math.ceil(top / step)
        Y = lambda y: 440 - 330 * y / ymax
        yticks = [i * step for i in range(int(round(ymax / step)) + 1)]
    parts = [
        '<svg xmlns="http://www.w3.org/2000/svg" width="1040" height="570">',
        '<rect width="1040" height="570" fill="#fff"/>',
        '<g font-family="Arial,sans-serif" fill="#172033">',
        f'<text x="40" y="35" font-size="23">{html.escape(title)}</text>',
        f'<text x="40" y="65" font-size="13">{html.escape(subtitle)}</text>',
        f'<text x="90" y="95" font-size="13">{html.escape(ylabel)}</text>',
    ]
    for y in yticks:
        parts += [
            f'<path d="M90 {Y(y)} H780" stroke="#e2e8f0"/>',
            f'<text x="78" y="{Y(y)+4}" text-anchor="end" font-size="12">{tick_label(y)}</text>',
        ]
    ticks = sorted(set(p[0] for p in allp))
    if not logx:
        ticks = [lo + (hi - lo) * i / 5 for i in range(6)]
    elif len(ticks) > 9:
        ticks = [ticks[round(i * (len(ticks) - 1) / 7)] for i in range(8)]
    for x in ticks:
        parts.append(f'<text x="{X(x)}" y="463" font-size="12" text-anchor="middle">{tick_label(x)}</text>')
    for x, label in vlines:
        if lo <= tx(x) <= hi:
            parts.extend(
                [
                    f'<path d="M{X(x)} 110 V440" stroke="#64748b" stroke-dasharray="4 4"/>',
                    f'<text x="{X(x)+4}" y="126" font-size="11">{html.escape(label)}</text>',
                ]
            )
    colors = ["#2563eb", "#dc2626", "#059669", "#9333ea", "#ea580c", "#0891b2"]
    for j, (label, ps) in enumerate(series):
        color = colors[j % len(colors)]
        points = " ".join(f"{X(p[0])},{Y(p[1])}" for p in ps)
        if label not in points_only:
            parts.append(
                f'<polyline points="{points}" stroke="{color}" fill="none" stroke-width="2"/>'
            )
        for x, mn, l, h in ps:
            parts.extend(
                [
                    f'<path d="M{X(x)} {Y(l)} V{Y(h)} M{X(x)-3} {Y(l)} H{X(x)+3} M{X(x)-3} {Y(h)} H{X(x)+3}" stroke="{color}"/>',
                    f'<circle cx="{X(x)}" cy="{Y(mn)}" r="{5 if label in points_only else 3}" fill="{color}"/>',
                ]
            )
        parts.append(
            f'<text x="800" y="{115+j*23}" font-size="12" fill="{color}">{html.escape(label)}</text>'
        )
    parts.extend(
        [
            f'<text x="435" y="500" text-anchor="middle" font-size="14">{html.escape(xlabel)}</text>',
            f'<text x="40" y="540" font-size="12">{html.escape(notes)}</text>',
            "</g></svg>",
        ]
    )
    path = pathlib.Path(path)
    path.parent.mkdir(exist_ok=True, parents=True)
    path.write_text("\n".join(parts))


def dotplot(path, title, subtitle, xlabel, categories, series, ref=1.0, ref_label=""):
    """Categorical dot plot: one row per category, one coloured dot per series.

    series: [(label, [(median, min, max) per category])]. The x axis is log2,
    so slowdowns and speedups get equal room; a dashed line marks `ref`.
    """
    vals = [v for _, pts in series for p in pts for v in p[1:]] + [ref]
    lo = math.floor(math.log2(min(vals)))
    hi = math.ceil(math.log2(max(vals)))
    if hi - lo < 2:
        hi = lo + 2
    left, right = 300, 900
    X = lambda v: left + (right - left) * (math.log2(v) - lo) / (hi - lo)
    row_h, top = 46, 120
    height = top + row_h * len(categories) + 90
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="1040" height="{height}">',
        f'<rect width="1040" height="{height}" fill="#fff"/>',
        '<g font-family="Arial,sans-serif" fill="#172033">',
        f'<text x="40" y="35" font-size="23">{html.escape(title)}</text>',
        f'<text x="40" y="62" font-size="13">{html.escape(subtitle)}</text>',
    ]
    colors = ["#2563eb", "#dc2626", "#059669", "#9333ea", "#ea580c", "#0891b2"]
    lx = left
    for j, (label, _) in enumerate(series):
        c = colors[j % len(colors)]
        parts += [f'<circle cx="{lx}" cy="92" r="5" fill="{c}"/>',
                  f'<text x="{lx + 10}" y="96" font-size="13" fill="{c}">{html.escape(label)}</text>']
        lx += 30 + 8 * len(label)
    bottom = top + row_h * len(categories)
    for k in range(lo, hi + 1):
        v = 2.0 ** k
        parts += [f'<path d="M{X(v)} {top - 8} V{bottom}" stroke="#e2e8f0"/>',
                  f'<text x="{X(v)}" y="{bottom + 18}" font-size="12" text-anchor="middle">{tick_label(v)}x</text>']
    parts.append(f'<path d="M{X(ref)} {top - 8} V{bottom}" stroke="#64748b" stroke-dasharray="5 4"/>')
    if ref_label:
        parts.append(f'<text x="{X(ref) + 5}" y="{top - 12}" font-size="11" fill="#64748b">{html.escape(ref_label)}</text>')
    n = len(series)
    for i, cat in enumerate(categories):
        y0 = top + row_h * i
        if i % 2 == 0:
            parts.append(f'<rect x="40" y="{y0}" width="{right - 40 + 20}" height="{row_h}" fill="#f8fafc"/>')
        parts.append(f'<text x="{left - 12}" y="{y0 + row_h / 2 + 4}" font-size="13" text-anchor="end">{html.escape(cat)}</text>')
        for j, (_, pts) in enumerate(series):
            m, a, b = pts[i]
            y = y0 + 8 + (row_h - 16) * (j + 0.5) / n
            c = colors[j % len(colors)]
            parts += [f'<path d="M{X(a)} {y} H{X(b)}" stroke="{c}"/>',
                      f'<circle cx="{X(m)}" cy="{y}" r="4.5" fill="{c}"/>']
    parts += [f'<text x="{(left + right) / 2}" y="{bottom + 48}" text-anchor="middle" font-size="14">{html.escape(xlabel)}</text>',
              "</g></svg>"]
    path = pathlib.Path(path)
    path.parent.mkdir(exist_ok=True, parents=True)
    path.write_text("\n".join(parts))
