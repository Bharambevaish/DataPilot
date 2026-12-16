"""
Build docs/DataPilot-Project-Guide.pdf from the two markdown documents.

    python scripts/build_pdf.py

What it needs, and why there is no pure-Python route here:

  * pandoc  -- markdown to HTML, including the table of contents.
  * Chromium, driven by Playwright -- HTML to PDF. A browser is used rather
    than a PDF library because the browser is the thing that already knows how
    to lay out tables, code blocks and page breaks from CSS.

Both are checked for before anything is written, and the script says what is
missing rather than failing halfway.

The styling lives in docs/pdf/print.css and the cover page in docs/pdf/title.md,
so the look can be changed without touching this file.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PDF_DIR = ROOT / "docs" / "pdf"
OUTPUT = ROOT / "docs" / "DataPilot-Project-Guide.pdf"

# In reading order. The guide explains the project; the prep questions you on it.
SOURCES = [ROOT / "docs" / "PROJECT_GUIDE.md",
           ROOT / "docs" / "INTERVIEW_PREP.md"]

TITLE = "DataPilot -- project guide and interview preparation"

PDF_SCRIPT = """
const {{ chromium }} = require('playwright');
(async () => {{
  const browser = await chromium.launch();
  const page = await browser.newPage();
  await page.goto('file://{html}', {{ waitUntil: 'networkidle' }});
  await page.pdf({{
    path: '{out}',
    format: 'A4',
    printBackground: true,
    displayHeaderFooter: true,
    headerTemplate: '<div></div>',
    footerTemplate:
      '<div style="width:100%;font-size:8px;color:#777;' +
      'font-family:Helvetica,Arial,sans-serif;padding:0 16mm;' +
      'display:flex;justify-content:space-between;">' +
      '<span>{title}</span><span class="pageNumber"></span></div>',
    margin: {{ top: '14mm', bottom: '16mm', left: '16mm', right: '16mm' }},
  }});
  await browser.close();
}})();
"""


def need(tool: str, hint: str) -> None:
    if shutil.which(tool) is None:
        sys.exit(f"{tool} is not installed. {hint}")


def strip_duplicate_contents(markdown: str) -> str:
    """
    Drop a document's hand-written Contents list.

    Each markdown file carries one so it reads well on GitHub. pandoc builds a
    better one for the PDF, and two tables of contents in a row looks careless.
    """
    if "## Contents" not in markdown:
        return markdown
    start = markdown.index("## Contents")
    rest = markdown.index("\n## ", start + 1)
    return markdown[:start] + markdown[rest + 1:]


def main() -> int:
    need("pandoc", "Install it with: sudo apt install pandoc")
    need("node", "Node is needed to drive Chromium through Playwright.")
    for source in SOURCES + [PDF_DIR / "print.css", PDF_DIR / "title.md"]:
        if not source.exists():
            sys.exit(f"missing: {source.relative_to(ROOT)}")

    with tempfile.TemporaryDirectory() as workspace:
        work = Path(workspace)

        # The stylesheet is inlined rather than linked, so the HTML can be
        # opened or moved anywhere without losing its styling.
        head = work / "head.html"
        head.write_text("<style>\n"
                        + (PDF_DIR / "print.css").read_text(encoding="utf-8")
                        + "\n#title-block-header { display: none; }\n</style>\n",
                        encoding="utf-8")

        bodies = []
        for source in SOURCES:
            trimmed = work / source.name
            trimmed.write_text(
                strip_duplicate_contents(source.read_text(encoding="utf-8")),
                encoding="utf-8")
            bodies.append(str(trimmed))

        cover = work / "title.html"
        subprocess.run(["pandoc", "-f", "markdown+fenced_divs", "-t", "html5",
                        str(PDF_DIR / "title.md"), "-o", str(cover)], check=True)

        body = work / "body.html"
        subprocess.run(["pandoc", "-s", "--toc", "--toc-depth=3",
                        "-f", "markdown+pipe_tables", "-t", "html5",
                        "--metadata", f"title={TITLE}",
                        "-H", str(head), *bodies, "-o", str(body)], check=True)

        # pandoc puts the table of contents first; the cover page has to go in
        # front of it, which the template cannot express.
        html = body.read_text(encoding="utf-8")
        if '<nav id="TOC"' not in html:
            sys.exit("pandoc produced no table of contents -- check --toc")
        html = html.replace('<nav id="TOC"',
                            cover.read_text(encoding="utf-8") + '\n<nav id="TOC"', 1)
        page = work / "book.html"
        page.write_text(html, encoding="utf-8")

        script = work / "topdf.js"
        script.write_text(PDF_SCRIPT.format(html=page, out=OUTPUT, title=TITLE),
                          encoding="utf-8")
        result = subprocess.run(["node", str(script)], capture_output=True, text=True)
        if result.returncode != 0:
            sys.exit("Chromium could not render the PDF:\n" + result.stderr.strip())

    print(f"wrote {OUTPUT.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
