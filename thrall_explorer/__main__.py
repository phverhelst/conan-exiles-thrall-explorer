"""Ligne de commande : python -m thrall_explorer game.db [-o thralls.html] [--json f.json]"""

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
    data["saved_at"] = mtime.strftime("%d/%m/%Y %H:%M")
    return data


def render_html(payload):
    template = resources.files(__package__).joinpath("template.html").read_text(encoding="utf-8")
    blob = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    blob = blob.replace("</", "<\\/")  # pas de fermeture de balise script dans les données
    return template.replace("/*DATA*/", blob)


def main(argv=None):
    ap = argparse.ArgumentParser(
        prog="thrall_explorer",
        description="Lit une sauvegarde Conan Exiles (game.db) et produit un viewer HTML des followers.")
    ap.add_argument("db", help="chemin vers game.db (ou une copie)")
    ap.add_argument("-o", "--output", default="thralls.html", help="fichier HTML à produire")
    ap.add_argument("--json", help="exporter aussi les données brutes en JSON")
    ap.add_argument("--perks", help="fichier JSON {identifiant: nom} pour nommer les perks")
    ap.add_argument("--stats", default="thrall_stats.csv",
                    help="table de référence des thralls (CSV du tableur de Xevyr, défaut : thrall_stats.csv)")
    ap.add_argument("--update-stats", action="store_true",
                    help="télécharger la dernière version de la table de référence vers --stats")
    args = ap.parse_args(argv)

    if not os.path.isfile(args.db):
        sys.exit(f"Fichier introuvable : {args.db}")

    perk_names = None
    if args.perks:
        with open(args.perks, encoding="utf-8") as fh:
            perk_names = {k: v for k, v in json.load(fh).items() if v}

    if args.update_stats:
        print(f"Téléchargement de la table de référence -> {args.stats}")
        analysis.download_reference(args.stats)
    ref = None
    if os.path.isfile(args.stats):
        ref = analysis.load_reference(args.stats)
        print(f"Table de référence : {len(ref)} thralls ({args.stats})")
    else:
        print(f"Pas de table de référence ({args.stats}) : multiplicateurs et PV projetés indisponibles.\n"
              f"  Lancer avec --update-stats pour la télécharger ({analysis.SHEET_URL}).")

    # On travaille sur une copie : le jeu peut avoir la base ouverte (journal WAL).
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
    print(f"{n} followers extraits -> {args.output}")


if __name__ == "__main__":
    main()
