"""Extract followers (thralls, performers, pets, mounts) from game.db.

Sources in the database:
  properties        per-object blobs (name, progression, appearance, owner...)
  character_stats   computed values: level, health, attributes (perks included)
  actor_position    actor position and class
  characters/guilds owner names
"""

import re
import sqlite3

from . import uprops as U

# ECharIntStatID identifiers observed in character_stats (stat_type = 0).
# Order confirmed by the Funcom wiki page "Thralls/Pets progression system" and
# by correlation with BaseStats/StatGrowth in m_ProgressionInfo.
STAT_HEALTH = 1
STAT_LEVEL = 4
ATTRIBUTES = [
    # (key, stat id, internal name, label, abbreviation)
    ("strength", 17, "AttributeMight", "Strength", "STR"),
    ("agility", 19, "AttributeAthleticism", "Agility", "AGI"),
    ("vitality", 14, "AttributeHealth", "Vitality", "VIT"),
    ("grit", 15, "AttributeStamina", "Grit", "GRT"),
    ("accuracy", 18, "AttributeAccuracy", "Accuracy", "ACC"),
    ("encumbrance", 16, "AttributeEncumbrance", "Encumbrance", "ENC"),
    ("survival", 20, "AttributeMetabolism", "Survival", "SUR"),
]

KNOWN_FACTIONS = [
    "Heirs_of_the_North", "Forgotten_Tribe", "Black_Hand", "Darfari_Cannibals",
    "Dogs", "Exile", "Relic_Hunters", "Lemurian", "Votaries", "Cimmerian",
    "Black_Ring", "Accursed", "Dragonmouth", "Dalinsia", "Sepermeru",
]

ROLES = {
    "Entertainer": "Performer", "Surge_Sorcerer": "Sorcerer",
    "Pir_Archer": "Archer (pirate)", "Pir_Fighter": "Fighter (pirate)",
    "PriestSet": "Priest of Set", "PriestMitra": "Priest of Mitra",
    "PriestYog": "Priest of Yog", "PriestYmir": "Priest of Ymir",
    "PriestCrom": "Priest of Crom", "PriestDerketo": "Priest of Derketo",
    "PriestJhebbal": "Priest of Jhebbal Sag",
}

RACES = ("Cimmerian", "Nordheimer", "Zamorian", "Stygian", "Shemite", "Hyborian",
         "Kushite", "Darfari", "Khitan", "Hyrkanian", "Zingarian", "Lemurian")

PET_HINTS = [
    # (class substring, kind, species)
    ("Horse", "mount", "Horse"), ("Camel", "mount", "Camel"),
    ("Rhino", "mount", "Rhino"), ("HouseCat", "pet", "Cat"),
    ("BobCat", "pet", "Bobcat"), ("Tiger", "pet", "Tiger"),
    ("Wolf", "pet", "Wolf"), ("Dog", "pet", "Dog"),
    ("Bear", "pet", "Bear"), ("Elephant", "pet", "Elephant"),
    ("Cobra", "pet", "Cobra"), ("Frost_Giant", "pet", "Frost giant"),
    ("Golem", "golem", "Golem"),
]


def short_class(path):
    return path.rsplit(".", 1)[-1].removesuffix("_C") if path else ""


def split_camel(s):
    return re.sub(r"(?<=[a-z])(?=[A-Z])", " ", s)


def parse_spawn_row(row):
    """Exile_Cook_1_Zamorian -> faction, role, tier, race (best effort)."""
    info = {"faction": None, "role": None, "tier": None, "row_race": None, "unique": False}
    if not row:
        return info
    rest = row
    for f in KNOWN_FACTIONS:
        if row.startswith(f + "_"):
            info["faction"] = f.replace("_", " ")
            rest = row[len(f) + 1:]
            break
    m = re.match(r"(?P<role>.+?)_(?P<tier>[1-4])[a-z]?(?:_(?P<race>.+))?$", rest)
    if m:
        role = m.group("role")
        info["role"] = ROLES.get(role, split_camel(role.replace("_", " ")))
        info["tier"] = int(m.group("tier"))
        info["row_race"] = m.group("race")
    else:
        # No "role_tier" pattern: unique thrall (fixed spawn) or special case.
        info["unique"] = True
        info["role"] = split_camel(rest.replace("_", " "))
    return info


def classify(cls):
    if "Entertainer" in cls:
        return "performer", None
    if "Companion" in cls:
        return "companion", None
    if "Barkeeper" in cls:
        return "barkeeper", None
    if "Humanoid" in cls:
        return "thrall", None
    for hint, kind, species in PET_HINTS:
        if hint.lower() in cls.lower():
            return kind, species
    return "other", None


def safe(fn, blob, default=None):
    try:
        return fn(blob)
    except Exception:
        return default


def load(path):
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)

    # Owners
    chars = {cid: name for cid, name in con.execute("select id, char_name from characters")}
    guilds = {gid: name for gid, name in con.execute("select guildId, name from guilds")}

    # Followers = objects that have a thrall component (ThrallInfo)
    ids = [r[0] for r in con.execute(
        "select distinct object_id from properties where name like '%ThrallInfo'")]

    positions = {}
    for cls, i, x, y, z in con.execute("select class, id, x, y, z from actor_position"):
        positions[i] = (cls, x, y, z)

    followers = []
    for oid in ids:
        props = {}
        for name, value in con.execute(
                "select name, value from properties where object_id = ?", (oid,)):
            props[name.split(".", 1)[1] if "." in name else name] = value
        stats = dict(con.execute(
            "select stat_id, stat_value from character_stats where char_id = ? and stat_type = 0",
            (oid,)).fetchall())
        cls_path, x, y, z = positions.get(oid, ("", None, None, None))
        cls = short_class(cls_path)
        kind, species = classify(cls)

        row = safe(U.decode_string, props.get("SourceSpawnTable"), "")
        spawn = parse_spawn_row(row)
        custom_name = (safe(U.decode_text, props.get("ThrallName"))
                       or safe(U.decode_text, props.get("PetName")))

        layout = safe(U.decode_tagged_blob, props.get("CharacterLayout"), {}) or {}
        enum_params = layout.get("EnumParams", {})
        race = enum_params.get("Race", "").replace("CharacterRace::", "")
        if race in ("", "None"):
            race = spawn["row_race"] if spawn["row_race"] in RACES else None
        god = enum_params.get("God", "").replace("CharacterGod::", "")
        god = None if god in ("", "None") else god
        female = layout.get("BoolParams", {}).get("IsFemale") if layout else None

        prog = safe(U.decode_tagged_blob, props.get("m_ProgressionInfo"), {}) or {}
        growth = prog.get("StatGrowth", {})
        food = prog.get("FoodGrowthBonus", {})
        base = prog.get("BaseStats", {})

        attrs = {}
        for key, sid, internal, _label, _abbr in ATTRIBUTES:
            enum_key = f"ECharIntStatID::{internal}"
            attrs[key] = {
                "value": int(stats.get(sid, 0)),
                "base": base.get(enum_key),
                "growth": round(growth[enum_key], 3) if enum_key in growth else None,
                "food": round(food[enum_key], 3) if enum_key in food else None,
            }

        owner_type, owner_id = safe(U.decode_owner, props.get("OwnerUniqueID"), (None, None))
        if owner_type == 3:
            owner = guilds.get(owner_id) or f"clan {owner_id}"
        elif owner_id is not None:
            owner = chars.get(owner_id) or f"character {owner_id}"
        else:
            owner = None

        home = safe(U.decode_vector, props.get("SavedHomeLocation"))

        def enum_tail(key):
            v = safe(U.decode_string, props.get(key))
            return v.split("::", 1)[1] if v and "::" in v else v

        if kind in ("pet", "mount", "golem"):
            spawn["tier"], spawn["unique"], spawn["faction"] = None, False, None
        if custom_name:
            name = custom_name
        elif kind == "companion":
            name = "Freya" if "Warrior" in cls else "Liu Fei" if "Sorcerer" in cls else split_camel(cls)
        elif species:
            name = species
        elif spawn["unique"]:
            name = spawn["role"]
        else:
            name = spawn["role"] or split_camel(cls)
            if race in RACES:
                name += " · " + race

        followers.append({
            "id": oid,
            "name": name,
            "custom_name": custom_name,
            "kind": kind,
            "species": species,
            "class": cls,
            "spawn_row": row,
            "faction": spawn["faction"],
            "role": spawn["role"],
            "tier": spawn["tier"],          # tier read from the spawn row id (or None)
            "unique": spawn["unique"],      # spawn row without a tier: unique or special
            "named": False,                 # set in analysis.py
            "race": race,
            "god": god,
            "female": female,
            "level": int(stats.get(STAT_LEVEL, 0)),
            "xp": safe(U.decode_int, props.get("m_ExperiencePoints"), 0),
            "xp_curve": safe(U.decode_string, props.get("m_XPCurveID")),
            "growth_id": safe(U.decode_string, props.get("m_GrowthID")),
            "perk_type": safe(U.decode_string, props.get("m_PerkType")),
            "perks": safe(U.decode_string_array, props.get("m_OwnedPerks"), []) or [],
            "food_tier": prog.get("CurrentFoodBonusTier"),
            "growth_rate1": prog.get("baseGrowthRate1"),
            "growth_rate2": prog.get("baseGrowthRate2"),
            "health": int(stats.get(STAT_HEALTH, 0)),
            "attributes": attrs,
            "tactic": enum_tail("TacticType"),
            "engage_follow": enum_tail("FollowingEngagementBehavior"),
            "engage_guard": enum_tail("GuardingEngagementBehavior"),
            "ai_state": enum_tail("ThrallAIState"),
            "owner": owner,
            "pos": [x, y, z] if x is not None else None,
            "home": home,
        })

    # Map context: every other placed actor (buildings, placeables)
    follower_ids = set(ids)
    world = [[round(x), round(y)] for i, (cls, x, y, z) in positions.items()
             if i not in follower_ids and x is not None]

    con.close()
    followers.sort(key=lambda f: (-f["level"], f["name"]))
    return {"followers": followers, "world": world,
            "players": list(chars.values()), "guilds": list(guilds.values())}
