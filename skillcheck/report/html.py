"""Writes the self-contained HTML dashboard (no network, no CDN: works offline and from file://)."""
from __future__ import annotations

import json
import os
from pathlib import Path

TEMPLATE = Path(__file__).with_name("template.html")


def _relativize(data: dict, report_dir: Path) -> None:
    for res in data.get("results", []):
        for run in res.get("runs", []):
            raw = run.get("raw_file")
            if raw:
                try:
                    run["raw_href"] = Path(os.path.relpath(raw, report_dir)).as_posix()
                except ValueError:       # different drive on Windows
                    run["raw_href"] = Path(raw).as_uri()


def write_html(data: dict, path: Path) -> Path:
    _relativize(data, path.parent)
    payload = json.dumps(data, default=str)
    # The payload contains text from untrusted skills. It is placed in a JSON <script> block (never executed)
    # and every string is inserted into the page with textContent. Escape sequences that could close the block.
    payload = payload.replace("</", "<\\/").replace("<!--", "<\\!--").replace(" ", "\\u2028").replace(
        " ", "\\u2029")
    html = TEMPLATE.read_text(encoding="utf-8").replace("/*__SKILLCHECK_DATA__*/", payload)
    path.write_text(html, encoding="utf-8")
    return path
