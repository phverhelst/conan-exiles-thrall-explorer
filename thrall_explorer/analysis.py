"""Follower potential: level-20 projection and combat indicators.

Two sources:
  the save            — current attributes, growth rates, level;
  the reference table — Xevyr's community spreadsheet "Conan Thrall Stats",
                        whose ID column equals the SourceSpawnTable row name:
                        base health, health per Vitality point, hidden damage
                        multipliers, damage bonus per attribute point.

All formulas are deliberately simple and explicit so they can be checked and
corrected.

Progression (Funcom wiki, "Thralls/Pets progression system"): at each level,
each attribute gains a point with probability p = base growth rate 1 + growth
+ food bonus; on success, a second roll (base growth rate 2) grants one more
point. Expected gain per level: p * (1 + rate2).
Checked against a real save: a regression over 224 (thrall, attribute) pairs
gives 0.556 + 1.58 * growth, versus 0.56 + 1.4 * growth expected (the steeper
slope comes from perks, which favour the main attribute).

Health: base health + (Vitality - starting Vitality) * health per point.
Checked: exact match with the save for thralls without equipment; the surplus
seen on the others is attributed to equipment.

Damage: hidden multiplier * (1 + attribute * bonus per point / 100), using
Strength for strength weapons and Agility for agility weapons and bows. Player
bonuses (Authority, "follower damage" gear), server settings and the weapon
apply to every thrall alike, so they do not change the ranking.

Combat value = damage * health / 1000: roughly "how much damage a thrall deals
before going down", with equal healing and armour. It is a sorting key, not a
simulation.
"""

import csv
import math
import re
import urllib.request
from collections import defaultdict

MAX_LEVEL = 20
SHEET_ID = "1ZFwOkOq_cFQ7_-tzvcXlDxiZ8XWL5RD9zMSyPZN6Or0"
# Without a sheet parameter, gviz returns the first tab, which holds the most
# recent game version in this spreadsheet.
SHEET_CSV_URL = f"https://docs.google.com/spreadsheets/d/{SHEET_ID}/gviz/tq?tqx=out:csv"
SHEET_URL = f"https://docs.google.com/spreadsheets/d/{SHEET_ID}/edit"

ROMAN = re.compile(r"\s(?:I|II|III|IV)$")
# Generic names carried by thralls whose spawn row has no tier.
GENERIC_NAMES = ("Devotee", "Barkeeper", "Slaver")


def classify_tier(f):
    """Tier and "named" status.

    In game, T4 thralls carry a proper name. Spawn rows with a tier (..._4_...)
    give T4 directly. Spawn rows without a tier are unique thralls with a fixed
    spawn (Berserker, Lian, Teimos...), also named and of T4 rank, or generic
    cases (Devotee, barkeeper...). They are told apart by the reference table
    name: a name ending in a Roman numeral ("Nordheimer Fighter III") or listed
    in GENERIC_NAMES is generic. This is a heuristic.
    """
    ref_name = (f.get("ref") or {}).get("name") or ""
    if f["kind"] == "companion":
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
    """Spreadsheet CSV -> {ID: {...}} (columns located by their header)."""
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
        raise ValueError("ID / Melee Multiplier columns not found in the reference table")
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
    """Expected attributes at level 20, with a standard deviation (future perks excluded)."""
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
        var = p * (1 + 3 * r2) - e * e  # gain per level is 0, 1 or 2
        out[key] = {"mean": round(a["value"] + n * e, 1),
                    "sd": round(math.sqrt(max(0.0, n * var)), 1),
                    "per_level": round(e, 3)}
    return {"levels_left": n, "attributes": out}


def combat(ref, attrs):
    """Combat indicators for a set of attributes (current or projected)."""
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
    best_melee, weapon = (melee_str, "strength") if melee_str >= melee_agi else (melee_agi, "agility")
    best, role = (best_melee, "melee") if best_melee >= ranged else (ranged, "ranged")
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
        if r and r.get("name") and not f.get("custom_name") \
                and f["kind"] in ("thrall", "companion", "barkeeper", "performer"):
            f["name"] = r["name"]
        proj = projection(f)
        f["proj"] = proj
        now = {k: a["value"] for k, a in f["attributes"].items()}
        at20 = {k: v["mean"] for k, v in proj["attributes"].items()}
        f["combat_now"] = combat(r, now)
        f["combat_20"] = combat(r, at20)
        if f["combat_now"] and f["combat_now"]["hp"] is not None:
            f["gear_hp"] = f["health"] - f["combat_now"]["hp"]
        else:
            f["gear_hp"] = None
    # Homonyms (e.g. four "Devotee" of different races): append the race.
    rows_by_name = defaultdict(set)
    for f in data["followers"]:
        rows_by_name[f["name"]].add(f["spawn_row"])
    for f in data["followers"]:
        if len(rows_by_name[f["name"]]) > 1 and " · " not in f["name"]:
            f["name"] += " · " + (f.get("race") or f["spawn_row"].rsplit("_", 1)[-1])
    data["reference_loaded"] = bool(ref)
    data["reference_url"] = SHEET_URL
    return data
