#!/usr/bin/env python3
"""Print the picks a gallery page sent back with its "Send picks" button.

Usage:
    picks.py [PAGE] [--json] [--dir DIR]

PAGE is the page's file name, its path or its http://localhost link; with no PAGE the most recently
sent picks are printed. The output is a Markdown list of the Envato item links, grouped by section
on a board, ready to hand back to the user. --json prints the stored file instead.

Picks live in DIR/picks/<page>.json (DIR defaults to ~/.cache/stock-asset-gallery), written by
gallery_server.py. They hold titles, authors and Envato links only: never a preview.

Standard library only.
"""
import argparse
import json
import sys
from pathlib import Path
from urllib.parse import urlsplit

import gallery_server


def picks_file(directory, page):
    folder = directory / gallery_server.PICKS_DIR
    if not page:
        files = sorted(folder.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True) if folder.is_dir() else []
        return files[0] if files else None
    name = Path(urlsplit(page).path).name if "://" in page else Path(page).name
    stem = name[:-len(".html")] if name.endswith(".html") else name
    return folder / f"{stem}.json"


def markdown(data):
    picks = data.get("picks") or []
    lines = [f"{len(picks)} pick(s) from {data.get('page', '?')}, sent {data.get('sent_at', '?')}:"]
    sections = []
    for p in picks:
        if p.get("section") not in sections:
            sections.append(p.get("section"))
    for section in sections:
        if len(sections) > 1 or section:
            lines.append("")
            lines.append(f"**{section or 'Results'}**")
            lines.append("")
        for p in picks:
            if p.get("section") == section:
                by = f" by {p['author']}" if p.get("author") else ""
                lines.append(f"- [{p.get('title') or p['link']}]({p['link']}){by}")
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("page", nargs="?", help="page name, path or link (default: the latest picks)")
    ap.add_argument("--json", action="store_true", help="print the stored JSON")
    ap.add_argument("--dir", default=str(gallery_server.DEFAULT_DIR), help="gallery folder")
    args = ap.parse_args()
    path = picks_file(Path(args.dir).expanduser(), args.page)
    if not path or not path.is_file():
        sys.exit(f"no picks sent yet{' for ' + args.page if args.page else ''}: "
                 "ask the user to press Send picks on the page")
    data = json.loads(path.read_text(encoding="utf-8"))
    print(json.dumps(data, ensure_ascii=False, indent=1) if args.json else markdown(data))


if __name__ == "__main__":
    main()
