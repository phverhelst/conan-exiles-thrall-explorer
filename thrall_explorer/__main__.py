"""Command line: python -m thrall_explorer game.db [-o thralls.html] [--json f.json]"""

import argparse
import datetime
import json
import os
import shutil
import sys
import tempfile
from importlib import resources

from . import analysis, save


def build_payload(db_path, perk_names=None, ref=None):
    data = save.load(db_path)
    analysis.analyse(data, ref)
    data["attributes"] = [[k, label, abbr] for k, _sid, _int, label, abbr in save.ATTRIBUTES]
    data["perk_names"] = perk_names or {}
    data["source"] = os.path.basename(db_path)
    mtime = datetime.datetime.fromtimestamp(os.path.getmtime(db_path))
    data["saved_at"] = mtime.strftime("%Y-%m-%d %H:%M")
    return data


def render_html(payload):
    template = resources.files(__package__).joinpath("template.html").read_text(encoding="utf-8")
    blob = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    blob = blob.replace("</", "<\\/")  # no closing script tag inside the data
    return template.replace("/*DATA*/", blob)


def main(argv=None):
    ap = argparse.ArgumentParser(
        prog="thrall_explorer",
        description="Read a Conan Exiles save (game.db) and build an HTML viewer of its followers.")
    ap.add_argument("db", help="path to game.db (or a copy)")
    ap.add_argument("-o", "--output", default="thralls.html", help="HTML file to write")
    ap.add_argument("--json", help="also export the extracted data as JSON")
    ap.add_argument("--perks", help="JSON file {perk id: name} to name perks")
    ap.add_argument("--stats", default="thrall_stats.csv",
                    help="thrall reference table (CSV of Xevyr's spreadsheet, default: thrall_stats.csv)")
    ap.add_argument("--update-stats", action="store_true",
                    help="download the latest reference table to --stats")
    args = ap.parse_args(argv)

    if not os.path.isfile(args.db):
        sys.exit(f"File not found: {args.db}")

    perk_names = None
    if args.perks:
        with open(args.perks, encoding="utf-8") as fh:
            perk_names = {k: v for k, v in json.load(fh).items() if v}

    if args.update_stats:
        print(f"Downloading reference table -> {args.stats}")
        analysis.download_reference(args.stats)
    ref = None
    if os.path.isfile(args.stats):
        ref = analysis.load_reference(args.stats)
        print(f"Reference table: {len(ref)} thralls ({args.stats})")
    else:
        print(f"No reference table ({args.stats}): damage multipliers and projected health unavailable.\n"
              f"  Run with --update-stats to download it ({analysis.SHEET_URL}).")

    # Work on a copy: the game may have the database open (WAL journal).
    with tempfile.TemporaryDirectory() as tmp:
        copy = os.path.join(tmp, "game.db")
        shutil.copy2(args.db, copy)
        for ext in ("-wal", "-shm"):
            if os.path.exists(args.db + ext):
                shutil.copy2(args.db + ext, copy + ext)
        payload = build_payload(copy, perk_names, ref)
        payload["source"] = os.path.basename(args.db)

    with open(args.output, "w", encoding="utf-8") as fh:
        fh.write(render_html(payload))
    if args.json:
        with open(args.json, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, ensure_ascii=False, indent=1)

    n = len(payload["followers"])
    print(f"{n} followers extracted -> {args.output}")


if __name__ == "__main__":
    main()
