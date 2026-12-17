"""
Build the project PDFs from the markdown documents.

    python scripts/build_pdf.py            # both
    python scripts/build_pdf.py prep       # just the interview handout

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

# Two documents are built from this script.
#
#   guide -- the long reference: how everything works, how to test it, and the
#            question bank. Has a cover page and a table of contents.
#   prep  -- the short handout to actually carry to an interview: the pitch,
#            the architecture, the results, 52 questions and the gaps to fix.
#            No cover and no contents; it starts on its title like a leaflet.
BOOKS = {
    "guide": {
        "output": ROOT / "docs" / "DataPilot-Project-Guide.pdf",
        "sources": [ROOT / "docs" / "PROJECT_GUIDE.md",
                    ROOT / "docs" / "INTERVIEW_PREP.md"],
        "title": "DataPilot -- project guide and interview preparation",
        "css": "print.css",
        "cover": "title.md",
        "toc": True,
    },
    "prep": {
        "output": ROOT / "docs" / "DataPilot-Interview-Prep.pdf",
        "sources": [ROOT / "docs" / "PLACEMENT_PREP.md"],
        "title": "DataPilot -- Interview Prep",
        "css": "prep.css",
        "cover": None,
        "toc": False,
    },
}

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
    headerTemplate:
      '<div style="width:100%;font-size:7.5px;color:#8a8a8a;' +
      'font-family:Helvetica,Arial,sans-serif;padding:0 15mm;">' +
      '<span>{title}</span></div>',
    footerTemplate:
      '<div style="width:100%;font-size:7.5px;color:#8a8a8a;' +
      'font-family:Helvetica,Arial,sans-serif;padding:0 15mm;' +
      'text-align:right;">Page <span class="pageNumber"></span> of ' +
      '<span class="totalPages"></span></div>',
    margin: {{ top: '16mm', bottom: '17mm', left: '15mm', right: '15mm' }},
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


def build(name: str, book: dict) -> None:
    """Render one book to PDF."""
    needed = [*book["sources"], PDF_DIR / book["css"]]
    if book["cover"]:
        needed.append(PDF_DIR / book["cover"])
    for source in needed:
        if not source.exists():
            sys.exit(f"missing: {source.relative_to(ROOT)}")

    with tempfile.TemporaryDirectory() as workspace:
        work = Path(workspace)

        # The stylesheet is inlined rather than linked, so the HTML can be
        # opened or moved anywhere without losing its styling.
        head = work / "head.html"
        head.write_text("<style>\n"
                        + (PDF_DIR / book["css"]).read_text(encoding="utf-8")
                        + "\n#title-block-header { display: none; }\n</style>\n",
                        encoding="utf-8")

        bodies = []
        for source in book["sources"]:
            trimmed = work / source.name
            trimmed.write_text(
                strip_duplicate_contents(source.read_text(encoding="utf-8")),
                encoding="utf-8")
            bodies.append(str(trimmed))

        pandoc = ["pandoc", "-s",
                  "-f", "markdown+pipe_tables+fenced_divs+task_lists",
                  "-t", "html5", "--metadata", f"title={book['title']}",
                  "-H", str(head), *bodies]
        if book["toc"]:
            pandoc[2:2] = ["--toc", "--toc-depth=3"]
        body = work / "body.html"
        subprocess.run([*pandoc, "-o", str(body)], check=True)
        html = body.read_text(encoding="utf-8")

        if book["cover"]:
            cover = work / "cover.html"
            subprocess.run(["pandoc", "-f", "markdown+fenced_divs", "-t", "html5",
                            str(PDF_DIR / book["cover"]), "-o", str(cover)],
                           check=True)
            # pandoc puts the table of contents first; the cover has to go in
            # front of it, which the template cannot express.
            if '<nav id="TOC"' not in html:
                sys.exit("pandoc produced no table of contents -- check --toc")
            html = html.replace('<nav id="TOC"',
                                cover.read_text(encoding="utf-8") + '\n<nav id="TOC"',
                                1)

        page = work / "book.html"
        page.write_text(html, encoding="utf-8")

        script = work / "topdf.js"
        script.write_text(
            PDF_SCRIPT.format(html=page, out=book["output"], title=book["title"]),
            encoding="utf-8")
        result = subprocess.run(["node", str(script)], capture_output=True, text=True)
        if result.returncode != 0:
            sys.exit("Chromium could not render the PDF:\n" + result.stderr.strip())

    print(f"wrote {book['output'].relative_to(ROOT)}")


def main() -> int:
    need("pandoc", "Install it with: sudo apt install pandoc")
    need("node", "Node is needed to drive Chromium through Playwright.")

    wanted = sys.argv[1:] or list(BOOKS)
    for name in wanted:
        if name not in BOOKS:
            sys.exit(f"unknown document '{name}'. Choose from: {', '.join(BOOKS)}")
    for name in wanted:
        build(name, BOOKS[name])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
