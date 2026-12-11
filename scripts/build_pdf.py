"""Build report/report.pdf and report/slides.pdf from the Markdown sources.

Optional; the study itself needs only the standard library. This step needs
the `markdown` package (pip install markdown) and Google Chrome or Chromium,
which prints the HTML to PDF:

    python scripts/build_pdf.py

Slides in report/slides.md are separated by lines containing only `---`.
"""

import os
import pathlib
import re
import shutil
import subprocess
import sys

import markdown

ROOT = pathlib.Path(__file__).resolve().parents[1]
REPORT = ROOT / "report"

BASE_CSS = """
body { font-family: Arial, Helvetica, sans-serif; color: #172033; }
code, pre { font-family: Menlo, Consolas, monospace; font-size: 0.9em; }
pre { background: #f1f5f9; padding: 8px 10px; border-radius: 4px; white-space: pre-wrap; }
table { border-collapse: collapse; margin: 8px 0; }
th, td { border: 1px solid #cbd5e1; padding: 3px 7px; }
th { background: #f1f5f9; }
img { max-width: 100%; }
a { color: #1d4ed8; text-decoration: none; }
"""

REPORT_CSS = BASE_CSS + """
@page { size: Letter; margin: 0.6in 0.65in; }
body { font-size: 9.5pt; line-height: 1.33; }
h1 { font-size: 17pt; margin: 0 0 4px; }
h2 { font-size: 13pt; margin: 14px 0 6px; border-bottom: 1px solid #cbd5e1; padding-bottom: 2px;
     break-after: avoid; }
h3 { font-size: 10.5pt; margin: 10px 0 4px; break-after: avoid; }
p, ul, ol { margin: 4px 0; }
li { margin: 1px 0; }
table { font-size: 8pt; break-inside: avoid; }
th, td { padding: 2px 5px; }
img { display: block; width: 72%; margin: 6px auto; break-inside: avoid; }
pre { padding: 4px 8px; }
"""

SLIDES_CSS = BASE_CSS + """
@page { size: 13.333in 7.5in; margin: 0; }
body { margin: 0; }
section { width: 13.333in; height: 7.5in; box-sizing: border-box; padding: 0.55in 0.8in;
          page-break-after: always; overflow: hidden; font-size: 19pt; line-height: 1.35; }
section:first-child { display: flex; flex-direction: column; justify-content: center;
                      background: #eff6ff; }
section:first-child h1 { font-size: 36pt; }
h1 { font-size: 30pt; margin: 0 0 14px; }
h2 { font-size: 27pt; margin: 0 0 16px; color: #1e3a8a; }
li { margin: 5px 0; }
table { font-size: 16pt; }
img { display: block; margin: 0 auto; max-height: 4.6in; }
"""


def find_chrome():
    candidates = [
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        "/Applications/Chromium.app/Contents/MacOS/Chromium",
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    ]
    for c in candidates:
        if os.path.exists(c):
            return c
    for name in ("google-chrome", "chromium", "chromium-browser", "chrome"):
        if shutil.which(name):
            return shutil.which(name)
    sys.exit("Chrome or Chromium not found")


def html_page(body, css, title):
    return (f"<!DOCTYPE html><html><head><meta charset='utf-8'><title>{title}</title>"
            f"<style>{css}</style></head><body>{body}</body></html>")


def to_pdf(chrome, html_text, out):
    tmp = REPORT / f".{out.stem}.html"   # inside report/ so ../figures links resolve
    tmp.write_text(html_text, encoding="utf-8")
    try:
        subprocess.run([chrome, "--headless=new", "--disable-gpu", "--no-pdf-header-footer",
                        f"--print-to-pdf={out}", tmp.as_uri()],
                       check=True, capture_output=True)
    finally:
        tmp.unlink()
    print("wrote", out.relative_to(ROOT))


LIST_ITEM = re.compile(r"^( *)([-*]|\d+\.) ")


def github_lists(text):
    """Adapt GitHub-style lists for Python-Markdown: nested items indented by
    2 spaces become 4, and a list that directly follows a paragraph line gets
    the blank line Python-Markdown needs."""
    out, in_code = [], False
    for line in text.split("\n"):
        if line.startswith("```"):
            in_code = not in_code
        m = None if in_code else LIST_ITEM.match(line)
        if m:
            line = " " * (2 * len(m.group(1))) + line[len(m.group(1)):]
            prev = out[-1] if out else ""
            if prev.strip() and not LIST_ITEM.match(prev) and not prev.startswith(" ") and not prev.startswith("|"):
                out.append("")
        out.append(line)
    return "\n".join(out)


def main():
    chrome = find_chrome()
    md = lambda text: markdown.markdown(github_lists(text), extensions=["tables", "fenced_code"])

    report = (REPORT / "report.md").read_text(encoding="utf-8")
    to_pdf(chrome, html_page(md(report), REPORT_CSS, "Track B report"), REPORT / "report.pdf")

    slides = (REPORT / "slides.md").read_text(encoding="utf-8").split("\n---\n")
    body = "".join(f"<section>{md(s)}</section>" for s in slides)
    to_pdf(chrome, html_page(body, SLIDES_CSS, "Track B slides"), REPORT / "slides.pdf")


if __name__ == "__main__":
    main()
