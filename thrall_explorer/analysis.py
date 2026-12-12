"""Potentiel des followers : projection au niveau 20 et indicateurs de combat.

Deux sources :
  la sauvegarde  — attributs actuels, taux de croissance, niveau ;
  la table de référence (tableur communautaire « Conan Thrall Stats » de Xevyr,
  colonne ID = nom de ligne SourceSpawnTable) — PV de base, PV par point de
  Vitalité, multiplicateurs de dégâts cachés, bonus de dégâts par point.

Toutes les formules sont volontairement simples et explicites, pour pouvoir
être vérifiées et corrigées.

Progression (wiki Funcom « Thralls/Pets progression system ») : à chaque niveau,
chaque attribut gagne un point avec une probabilité p = taux de base 1 +
croissance + bonus de nourriture ; en cas de succès, un second jet (taux de
base 2) donne un point supplémentaire. Gain attendu par niveau : p × (1 + q).
Vérifié sur la sauvegarde de référence : régression sur 224 couples
(thrall, attribut) -> 0,556 + 1,58 × croissance, pour 0,56 + 1,4 × croissance
attendus (l'écart de pente vient des perks, qui favorisent l'attribut principal).

PV : PV de base + (Vitalité − Vitalité de départ) × PV par point.
Vérifié : égalité exacte avec la sauvegarde pour les thralls sans équipement ;
l'excédent observé chez les autres est attribué à l'équipement.

Dégâts : multiplicateur caché × (1 + attribut × bonus par point / 100),
avec la Force pour les armes de force et l'Agilité pour les armes d'agilité
et les arcs. Les bonus du joueur (Autorité, équipement « dégâts des
followers »), du serveur et des armes s'appliquent à tous les thralls de la
même façon : ils ne changent pas le classement.

Valeur de combat = dégâts × PV / 1000 : « combien de dégâts un thrall inflige
avant de tomber », à soins et armure égaux. C'est un indicateur de tri, pas une
simulation.
"""

import csv
import io
import math
import re
import urllib.request

MAX_LEVEL = 20
SHEET_ID = "1ZFwOkOq_cFQ7_-tzvcXlDxiZ8XWL5RD9zMSyPZN6Or0"
# Sans paramètre de feuille, gviz renvoie le premier onglet, qui est la version
# la plus récente du jeu dans ce tableur.
SHEET_CSV_URL = f"https://docs.google.com/spreadsheets/d/{SHEET_ID}/gviz/tq?tqx=out:csv"
SHEET_URL = f"https://docs.google.com/spreadsheets/d/{SHEET_ID}/edit"

COMBAT_KINDS = ("thrall", "compagnon")

ROMAN = re.compile(r"\s(?:I|II|III|IV)$")
# Noms génériques portés par des thralls sans palier dans leur identifiant.
GENERIC_NAMES = ("Devotee", "Barkeeper", "Slaver")


def classify_tier(f):
    """Palier et statut « nommé ».

    En jeu, les thralls T4 portent un nom propre. Les identifiants avec palier
    (…_4_…) donnent T4 directement. Les identifiants sans palier désignent des
    thralls uniques à emplacement fixe (Berserker, Lian, Teimos…), eux aussi
    nommés et de rang T4, ou des cas génériques (Devotee, tavernier…). On les
    distingue par le nom de la table de référence : un nom en chiffres romains
    (« Nordheimer Fighter III ») ou de la liste GENERIC_NAMES est générique.
    """
    ref_name = (f.get("ref") or {}).get("name") or ""
    if f["kind"] == "compagnon":
        f["named"], f["tier_inferred"] = True, False
        return
    if f["tier"] is not None:
        f["named"], f["tier_inferred"] = f["tier"] == 4, False
        return
    if f["unique"] and ref_name and not ROMAN.search(ref_name) \
            and not any(g in ref_name for g in GENERIC_NAMES):
        f["tier"], f["named"], f["tier_inferred"] = 4, True, True
    else:
        f["named"], f["tier_inferred"] = False, False


def download_reference(path, url=SHEET_CSV_URL):
    with urllib.request.urlopen(url, timeout=60) as resp:
        data = resp.read()
    with open(path, "wb") as fh:
        fh.write(data)
    return path


def _num(s):
    s = (s or "").strip().rstrip("%").replace(",", ".")
    try:
        return float(s)
    except ValueError:
        return None


def load_reference(path):
    """CSV du tableur -> {ID: {...}} (colonnes repérées par leur intitulé)."""
    with open(path, encoding="utf-8-sig") as fh:
        rows = list(csv.reader(fh))
    header = [h.strip().lower() for h in rows[0]]

    def col(*names):
        for n in names:
            if n in header:
                return header.index(n)
        return None

    c = {
        "name": col("name"), "id": col("id"), "type": col("thrall type"),
        "leveling": col("leveling"), "health": col("health"),
        "hpv": col("health/vitality"), "melee": col("melee multiplier"),
        "ranged": col("ranged multiplier"), "start_vit": col("starting vitality"),
        "start_str": col("starting strength"), "pct_str": col("damage bonus % per strength"),
        "start_agi": col("starting agility"), "pct_agi": col("damage bonus % per agility"),
        "armor": col("armor (wild)"), "armor_dr": col("armor dr (wild)"),
    }
    if c["id"] is None or c["melee"] is None:
        raise ValueError("colonnes ID / Melee Multiplier introuvables dans la table de référence")
    ref = {}
    for r in rows[1:]:
        if len(r) <= c["id"] or not r[c["id"]].strip():
            continue
        get = lambda k: r[c[k]] if c[k] is not None and c[k] < len(r) else ""
        ref[r[c["id"]].strip()] = {
            "name": get("name").strip(), "type": get("type").strip(),
            "leveling": get("leveling").strip(),
            **{k: _num(get(k)) for k in ("health", "hpv", "melee", "ranged", "start_vit",
                                         "start_str", "pct_str", "start_agi", "pct_agi",
                                         "armor", "armor_dr")},
        }
    return ref


def projection(f):
    """Attributs attendus au niveau 20, avec un écart-type (perks futurs exclus)."""
    n = max(0, MAX_LEVEL - f["level"])
    r1 = f.get("growth_rate1") or 0.4
    r2 = f.get("growth_rate2") or 0.4
    out = {}
    for key, a in f["attributes"].items():
        if a["growth"] is None:
            out[key] = {"mean": a["value"], "sd": 0.0, "per_level": 0.0}
            continue
        p = min(1.0, r1 + (a["growth"] or 0) + (a["food"] or 0))
        e = p * (1 + r2)
        var = p * (1 + 3 * r2) - e * e  # gain par niveau dans {0, 1, 2}
        out[key] = {"mean": round(a["value"] + n * e, 1),
                    "sd": round(math.sqrt(max(0.0, n * var)), 1),
                    "per_level": round(e, 3)}
    return {"levels_left": n, "attributes": out}


def combat(f, ref, attrs):
    """Indicateurs pour un jeu d'attributs (actuels ou projetés)."""
    if not ref or ref.get("melee") is None:
        return None
    s, a, v = attrs["strength"], attrs["agility"], attrs["vitality"]
    ps = (ref["pct_str"] or 0) / 100
    pa = (ref["pct_agi"] or 0) / 100
    hp = None
    if ref.get("health") is not None and ref.get("hpv") is not None:
        hp = ref["health"] + (v - (ref["start_vit"] or 0)) * ref["hpv"]
    melee_str = ref["melee"] * (1 + s * ps)
    melee_agi = ref["melee"] * (1 + a * pa)
    ranged = (ref["ranged"] or 0) * (1 + a * pa)
    best_melee, weapon = (melee_str, "force") if melee_str >= melee_agi else (melee_agi, "agilité")
    best, role = (best_melee, "mêlée") if best_melee >= ranged else (ranged, "distance")
    return {
        "hp": round(hp) if hp is not None else None,
        "melee_str": round(melee_str, 3), "melee_agi": round(melee_agi, 3),
        "ranged": round(ranged, 3),
        "best": round(best, 3), "best_role": role, "melee_weapon": weapon,
        "value": round(best * hp / 1000, 2) if hp is not None else None,
    }


def analyse(data, ref):
    for f in data["followers"]:
        r = ref.get(f["spawn_row"]) if ref else None
        f["ref"] = r
        classify_tier(f)
        if r and r.get("name") and not f.get("custom_name") and f["kind"] in ("thrall", "compagnon", "tavernier", "artiste"):
            f["name"] = r["name"]
        proj = projection(f)
        f["proj"] = proj
        now = {k: a["value"] for k, a in f["attributes"].items()}
        at20 = {k: v["mean"] for k, v in proj["attributes"].items()}
        f["combat_now"] = combat(f, r, now)
        f["combat_20"] = combat(f, r, at20)
        if f["combat_now"] and f["combat_now"]["hp"] is not None:
            f["gear_hp"] = f["health"] - f["combat_now"]["hp"]
        else:
            f["gear_hp"] = None
    # Homonymes (ex. quatre « Devotee » de races différentes) : on ajoute la race.
    from collections import defaultdict
    rows_by_name = defaultdict(set)
    for f in data["followers"]:
        rows_by_name[f["name"]].add(f["spawn_row"])
    for f in data["followers"]:
        if len(rows_by_name[f["name"]]) > 1 and " · " not in f["name"]:
            f["name"] += " · " + (f.get("race") or f["spawn_row"].rsplit("_", 1)[-1])
    data["reference_loaded"] = bool(ref)
    data["reference_url"] = SHEET_URL
    return data
