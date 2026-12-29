"""Turn the user guide's text files (docs/help/*.md) into the HTML pages the
app shows in Help > User Guide (client/help/*.html, plus contents.json).

The text files use a small part of Markdown:
  # Chapter title          ## Section            ### Sub-section
  - bullet                 1. numbered step
  ![caption](image_name)   an image from client/help/images (no .png)
  > Tip: ...               a highlighted note
  **bold**, `code`, [link text](other-chapter.html)
Run:  python3 scripts/build_help.py
"""

from __future__ import annotations

import html
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "docs" / "help"
OUT = ROOT / "client" / "help"

STYLE = """
body { font-family: sans-serif; font-size: 10.5pt; color: #222; }
h1 { color: #1f6f5c; font-size: 20pt; margin-bottom: 4px; }
h2 { color: #1f6f5c; font-size: 14pt; margin-top: 18px; border-bottom: 1px solid #cfe3dd; }
h3 { font-size: 11.5pt; margin-top: 12px; }
p.caption { color: #5f6b68; font-size: 9pt; margin-top: 2px; }
table.note { background-color: #fff6dc; }
table.note td { padding: 6px; }
code { background-color: #eef2f1; }
"""


def inline(text: str) -> str:
    text = html.escape(text, quote=False)
    text = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", text)
    text = re.sub(r"`(.+?)`", r"<code>\1</code>", text)
    text = re.sub(r"\[(.+?)\]\((.+?)\)", r'<a href="\2">\1</a>', text)
    return text


def convert(md: str) -> tuple[str, str, list[str]]:
    out, title, sections, para, lst = [], "", [], [], None

    def flush_para():
        if para:
            out.append(f"<p>{inline(' '.join(para))}</p>")
            para.clear()

    def close_list():
        nonlocal lst
        if lst:
            out.append(f"</{lst}>")
            lst = None

    for raw in md.splitlines():
        line = raw.rstrip()
        if not line.strip():
            flush_para()
            close_list()
            continue
        m = re.match(r"^(#{1,3}) (.+)$", line)
        if m:
            flush_para()
            close_list()
            level = len(m.group(1))
            text = m.group(2)
            if level == 1:
                title = text
            if level == 2:
                sections.append(text)
            anchor = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
            out.append(f'<a name="{anchor}"></a><h{level}>{inline(text)}</h{level}>')
            continue
        m = re.match(r"^!\[(.*?)\]\((.+?)\)$", line.strip())
        if m:
            flush_para()
            close_list()
            name = m.group(2)
            if not (OUT / "images" / f"{name}.png").exists():
                sys.exit(f"Missing screenshot: {name}")
            out.append(f'<p align="center"><img src="images/{name}.png" width="640"></p>')
            if m.group(1):
                out.append(f'<p class="caption" align="center">{inline(m.group(1))}</p>')
            continue
        if line.startswith("> "):
            flush_para()
            close_list()
            out.append(f'<table class="note" width="100%"><tr><td>{inline(line[2:])}</td></tr></table>')
            continue
        m = re.match(r"^(-|\d+\.) (.+)$", line.strip())
        if m:
            flush_para()
            kind = "ul" if m.group(1) == "-" else "ol"
            if lst != kind:
                close_list()
                out.append(f"<{kind}>")
                lst = kind
            out.append(f"<li>{inline(m.group(2))}</li>")
            continue
        if lst and raw.startswith("   "):  # continuation of a list item
            out[-1] = out[-1][:-5] + " " + inline(line.strip()) + "</li>"
            continue
        close_list()
        para.append(line.strip())
    flush_para()
    close_list()
    return title, "\n".join(out), sections


def main() -> None:
    order = json.loads((SRC / "order.json").read_text())
    contents = []
    for name in order:
        title, body, sections = convert((SRC / f"{name}.md").read_text(encoding="utf-8"))
        page = (f"<html><head><meta charset='utf-8'><title>{html.escape(title)}</title>"
                f"<style>{STYLE}</style></head><body>{body}</body></html>")
        (OUT / f"{name}.html").write_text(page, encoding="utf-8")
        contents.append({"file": f"{name}.html", "title": title, "sections": sections})
    (OUT / "contents.json").write_text(json.dumps(contents, indent=1), encoding="utf-8")
    used = set()
    for name in order:
        used |= set(re.findall(r"!\[.*?\]\((.+?)\)", (SRC / f"{name}.md").read_text()))
    unused = sorted(p.stem for p in (OUT / "images").glob("*.png") if p.stem not in used)
    print(f"Built {len(contents)} pages" + (f"; screenshots not used: {', '.join(unused)}" if unused else ""))


if __name__ == "__main__":
    main()
