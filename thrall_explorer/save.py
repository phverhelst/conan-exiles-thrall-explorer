"""Extraction des followers (thralls, artistes, familiers, montures) depuis game.db.

Sources dans la base :
  properties        blobs par objet (nom, progression, morphologie, propriétaire…)
  character_stats   valeurs calculées : niveau, PV, attributs (perks compris)
  actor_position    position et classe de l'acteur
  characters/guilds noms des propriétaires
"""

import re
import sqlite3

from . import uprops as U

# Identifiants ECharIntStatID observés dans character_stats (stat_type = 0).
# Ordre confirmé par le wiki Funcom « Thralls/Pets progression system » et
# par corrélation avec les BaseStats/StatGrowth de m_ProgressionInfo.
STAT_HEALTH = 1
STAT_LEVEL = 4
ATTRIBUTES = [
    # (clé, identifiant de stat, nom interne, libellé FR, abréviation)
    ("strength", 17, "AttributeMight", "Force", "FOR"),
    ("agility", 19, "AttributeAthleticism", "Agilité", "AGI"),
    ("vitality", 14, "AttributeHealth", "Vitalité", "VIT"),
    ("grit", 15, "AttributeStamina", "Ténacité", "TÉN"),
    ("accuracy", 18, "AttributeAccuracy", "Précision", "PRÉ"),
    ("encumbrance", 16, "AttributeEncumbrance", "Encombrement", "ENC"),
    ("survival", 20, "AttributeMetabolism", "Survie", "SUR"),
]

KNOWN_FACTIONS = [
    "Heirs_of_the_North", "Forgotten_Tribe", "Black_Hand", "Darfari_Cannibals",
    "Dogs", "Exile", "Relic_Hunters", "Lemurian", "Votaries", "Cimmerian",
    "Black_Ring", "Accursed", "Dragonmouth", "Dalinsia", "Sepermeru",
]

ROLES = {
    "Fighter": "Combattant", "Archer": "Archer", "Bearer": "Porteur",
    "Entertainer": "Artiste", "Dancer": "Danseur", "Cook": "Cuisinier",
    "Carpenter": "Charpentier", "Smelter": "Forgeron (fonderie)",
    "Blacksmith": "Forgeron", "Armorer": "Armurier", "Tanner": "Tanneur",
    "Alchemist": "Alchimiste", "Taskmaster": "Contremaître",
    "Priest": "Prêtre", "PriestSet": "Prêtre de Set", "PriestMitra": "Prêtre de Mitra",
    "PriestYog": "Prêtre de Yog", "PriestYmir": "Prêtre d'Ymir",
    "PriestCrom": "Prêtre de Crom", "PriestDerketo": "Prêtre de Derketo",
    "PriestJhebbal": "Prêtre de Jhebbal Sag", "Sorcerer": "Sorcier",
    "Surge_Sorcerer": "Sorcier", "Pir_Archer": "Archer (pirate)",
    "Pir_Fighter": "Combattant (pirate)", "Captain": "Capitaine",
}

RACES = {
    # race interne : (masculin, féminin)
    "Cimmerian": ("cimmérien", "cimmérienne"), "Nordheimer": ("nordique", "nordique"),
    "Zamorian": ("zamorien", "zamorienne"), "Stygian": ("stygien", "stygienne"),
    "Shemite": ("shémite", "shémite"), "Hyborian": ("hyborien", "hyborienne"),
    "Kushite": ("kushite", "kushite"), "Darfari": ("darfari", "darfari"),
    "Khitan": ("khitan", "khitane"), "Hyrkanian": ("hyrkanien", "hyrkanienne"),
    "Zingarian": ("zingaréen", "zingaréenne"), "Lemurian": ("lémurien", "lémurienne"),
}

PET_HINTS = [
    ("Horse", "monture", "Cheval"), ("Camel", "monture", "Chameau"),
    ("Rhino", "monture", "Rhinocéros"), ("HouseCat", "familier", "Chat"),
    ("BobCat", "familier", "Lynx"), ("Tiger", "familier", "Tigre"),
    ("Wolf", "familier", "Loup"), ("Dog", "familier", "Chien"),
    ("Bear", "familier", "Ours"), ("Elephant", "familier", "Éléphant"),
    ("Cobra", "familier", "Cobra"), ("Frost_Giant", "familier", "Géant du givre"),
    ("Golem", "golem", "Golem"),
]


def short_class(path):
    return path.rsplit(".", 1)[-1].removesuffix("_C") if path else ""


def split_camel(s):
    return re.sub(r"(?<=[a-z])(?=[A-Z])", " ", s)


def parse_spawn_row(row):
    """Exile_Cook_1_Zamorian -> faction, rôle, palier, race (au mieux)."""
    info = {"faction": None, "role": None, "tier": None, "row_race": None, "named": False}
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
        # Pas de motif « rôle_palier » : thrall nommé (unique) ou compagnon.
        info["named"] = True
        info["role"] = split_camel(rest.replace("_", " "))
    return info


def classify(cls):
    if "Entertainer" in cls:
        return "artiste", None
    if "Companion" in cls:
        return "compagnon", None
    if "Barkeeper" in cls:
        return "tavernier", None
    if "Humanoid" in cls:
        return "thrall", None
    for hint, kind, species in PET_HINTS:
        if hint.lower() in cls.lower():
            return kind, species
    return "autre", None


def safe(fn, blob, default=None):
    try:
        return fn(blob)
    except Exception:
        return default


def load(path):
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    con.row_factory = None

    # Propriétaires
    chars = {cid: name for cid, name in con.execute("select id, char_name from characters")}
    guilds = {gid: name for gid, name in con.execute("select guildId, name from guilds")}

    # Followers = objets ayant un composant thrall (ThrallInfo)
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
        god = enum_params.get("God", "").replace("CharacterGod::", "") or None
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
            owner = chars.get(owner_id) or f"personnage {owner_id}"
        else:
            owner = None

        home = safe(U.decode_vector, props.get("SavedHomeLocation"))

        def enum_tail(key):
            v = safe(U.decode_string, props.get(key))
            return v.split("::", 1)[1] if v and "::" in v else v

        if kind in ("familier", "monture", "golem"):
            spawn["tier"], spawn["named"], spawn["faction"] = None, False, None
        if custom_name:
            name = custom_name
        elif kind == "compagnon":
            name = "Freya" if "Warrior" in cls else "Liu Fei" if "Sorcerer" in cls else split_camel(cls)
        elif species:
            name = species
        elif spawn["named"]:
            name = spawn["role"]
        else:
            name = spawn["role"] or split_camel(cls)
            if race in RACES:
                name += " · " + RACES[race][1 if female else 0].capitalize()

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
            "tier": "nommé" if spawn["named"] else spawn["tier"],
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
            "health": int(stats.get(STAT_HEALTH, 0)),
            "attributes": attrs,
            "tactic": enum_tail("TacticType"),
            "engage_follow": enum_tail("FollowingEngagementBehavior"),
            "engage_guard": enum_tail("GuardingEngagementBehavior"),
            "ai_state": enum_tail("ThrallAIState"),
            "owner": owner,
            "pos": [x, y, z] if x is not None else None,
            "home": home,
            "layout": compact_layout(layout),
        })

    # Contexte de la carte : autres acteurs placés (bâtiments, placeables)
    follower_ids = set(ids)
    world = [[round(x), round(y)] for i, (cls, x, y, z) in positions.items()
             if i not in follower_ids and x is not None]

    con.close()
    followers.sort(key=lambda f: (-f["level"], f["name"]))
    return {"followers": followers, "world": world,
            "players": list(chars.values()), "guilds": list(guilds.values())}


def compact_layout(layout):
    """Ne garde que ce qui sert au portrait-robot."""
    if not layout:
        return None
    mesh = layout.get("MeshLayout", {})
    tint = layout.get("TintLayout", {})
    scal = layout.get("ScalarParams", {})
    out = {
        "head": mesh.get("Head"), "hair": mesh.get("Hair"),
        "facial_hair": mesh.get("FacialHair"),
        "skin": tint.get("Skin"), "hair_tint": tint.get("Hair"),
        "eyebrows": tint.get("Eyebrows"), "warpaint": tint.get("Warpaint"),
        "female": layout.get("BoolParams", {}).get("IsFemale", False),
        "race": layout.get("EnumParams", {}).get("Race", "").replace("CharacterRace::", ""),
    }
    for k in ("Height", "EyeSize", "EyeAngle", "NoseSize", "NoseWidth",
              "JawWidth", "ChinWidth", "CheekWidth", "LipSize", "EarSize"):
        if k in scal:
            out[k] = round(scal[k], 3)
    return out
