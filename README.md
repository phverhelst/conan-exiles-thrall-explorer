# Conan Exiles — Thrall Explorer

A small Python tool (standard library only) that reads a Conan Exiles save
(`game.db`) and builds a self-contained HTML page to organise the followers of
a game: thralls, performers, pets, mounts, golems and companions.

The page is mainly meant to answer **which thrall to level for the endgame**.
Each follower is projected to level 20 (expected attributes, with a standard
deviation) and compared using its hidden damage multipliers and its health per
Vitality point. These values vary a lot between thralls and the game does not
show them. By default the table is sorted by a "combat value at level 20". It
can be filtered by kind, tier (T1 to T4), named thralls only, spawn type
(random camp spawn or unique fixed spawn), faction, level range or free text,
and the attribute columns can switch between current and projected values.

Each follower has a detail sheet: a plain-language verdict (best use, rank
among your fighters, levels and perks left), a now / level-20 comparison for
melee (strength or agility weapon), ranged and health, the attributes with
their expected gain per level, the reference profile, perks, behaviour,
position and the admin command `TeleportPlayer`. A map shows the position of
every follower, and the CSV export covers the current selection.

## Usage

```bash
# From the repository folder, with the game closed (or on a copy of the save):
python3 -m thrall_explorer "$HOME/.steam/steam/steamapps/common/Conan Exiles/ConanSandbox/Saved/game.db" --update-stats -o thralls.html
xdg-open thralls.html
```

`--update-stats` downloads the thrall reference table (see below) on the first
run; it is reused afterwards.

Options:

```
-o, --output FILE      HTML page to write (default: thralls.html)
--stats FILE           thrall reference table (default: thrall_stats.csv)
--update-stats         download the latest version of that table
--json FILE            also export the extracted data as JSON
--perks FILE           JSON {perk id: name} to display perk names
```

The program copies the database (with its `-wal`/`-shm` files if any) to a
temporary folder and opens it read-only. It never writes to the save. On the
Isle of Siptah the save is called `dlc_siptah.db`.

## What the save contains

`game.db` is an SQLite database. Followers are the objects that have a thrall
component (`…ThrallComponent_C.ThrallInfo` in the `properties` table).

| Source | Data used |
|---|---|
| `properties` | custom name (`ThrallName`, `PetName`), spawn row (`SourceSpawnTable` → faction, role, tier, race), progression (`m_ProgressionInfo`: base, growth, food bonus, base growth rates), perks (`m_OwnedPerks`), XP, tactic, behaviour, owner, home (`SavedHomeLocation`), appearance (`CharacterLayout`) |
| `character_stats` (`stat_type = 0`) | effective values: 1 = health, 4 = level, 14 = Vitality, 15 = Grit, 16 = Encumbrance, 17 = Strength, 18 = Accuracy, 19 = Agility, 20 = Survival |
| `actor_position` | current position and actor class |
| `characters`, `guilds` | owner names |

The `properties` blobs start with a 12-byte header (version `0x20c` for UE5,
`0x1ff` for UE4 blobs that have not been rewritten since the game moved to
UE5), followed either by a raw value or by a list of Unreal "tagged"
properties. `thrall_explorer/uprops.py` decodes both formats and cleanly skips
unknown types using the declared size of each tag.

The mapping between stat ids and attributes comes from the official Funcom wiki
("Thralls/Pets progression system"), which gives the order of the internal
names, and was confirmed by correlation with each follower's progression data.

## How potential is computed

The save provides current attributes, growth rates (`m_ProgressionInfo`) and
level. What an attribute point is worth, however, depends on the thrall
template and comes from the game's data tables, which are not in the save. It
is taken from
[Xevyr's community spreadsheet "Conan Thrall Stats"](https://docs.google.com/spreadsheets/d/1ZFwOkOq_cFQ7_-tzvcXlDxiZ8XWL5RD9zMSyPZN6Or0/edit),
whose *ID* column is exactly the save's `SourceSpawnTable`. `--update-stats`
downloads its first tab, which holds the most recent game version. The
spreadsheet only covers humanoids, so pets and mounts have no combat
indicators. It is not redistributed in this repository.

**Progression.** At each level, each attribute gains a point with probability
p = base growth rate 1 + growth + food bonus, and a second roll (base growth
rate 2) can add one more. The expected gain per level is p × (1 + rate 2),
in practice (0.4 + growth) × 1.4. A regression over 224 (thrall, attribute)
pairs from a real save gives 0.556 + 1.58 × growth, which confirms the model;
the steeper slope comes from perks. Future perks (levels 10, 15 and 20) are
random and are not projected.

**Health.** Health = base health + (Vitality − starting Vitality) × health per
point. For thralls without equipment the formula matches the save exactly; the
surplus on the others is shown as an equipment bonus.

**Damage.** Hidden multiplier × (1 + attribute × bonus per point), using
Strength for strength weapons and Agility for agility weapons and bows. Bonuses
that apply to every thrall (player Authority, "follower damage" gear, server
settings, the weapon) do not change the ranking and are ignored.

**Combat value** = best multiplier × health / 1000, roughly "how much damage the
thrall deals before going down", with equal healing and armour. It is a
simple, revisable sorting key, not a combat simulation. Unusual values in the
reference table (more than 200 health per Vitality point) are flagged in the
detail sheet.

## Tiers and named thralls

The tier is read from the spawn row id (`…_4_…` for T4). In game, T4 thralls
carry a proper name, which the reference table confirms. Spawn rows without a
tier (`Forgotten_Tribe_Berserker`, `Heirs_of_the_North_Lian`, `Teimos`…) are
unique thralls with a fixed spawn. They are classified as T4 and named when the
reference table gives them a proper name; otherwise (Devotee, barkeeper, names
ending in a Roman numeral) they stay without a tier. This is a heuristic:
`classify_tier` in `analysis.py`.

## Known limitations

**Perks** are only stored by their internal id (`10`, `266`, `Freya1a`…); their
names live in the game's data tables, not in the save. Their effect is already
included in the displayed attributes. To get names, copy `perks.example.json`
to `perks.json`, fill it in as you play by reading the names in game, and pass
it with `--perks perks.json`.

**Names** come, in this order, from the save (custom or localised names), from
the reference table (e.g. "Ogra the Headcleaver"), then from the spawn row
(e.g. `Exile_Cook_1_Zamorian` gives "Cook · Zamorian").

**Wild thralls are not in the save.** Only persistent actors are stored
(buildings, placeables, your followers); camp NPCs, including named thralls
waiting to be captured, are spawned at runtime and never written to `game.db`.
The tool can therefore not locate thralls to capture.

**The map** is a point cloud without a background map. The "Mirror" buttons
orient it like the in-game map. To reach a follower in game, the most reliable
way is the `TeleportPlayer X Y Z` admin console command (single player, or as
a server admin). The base game can also show followers on the map: tick them in
the *Followers* tab of the character menu.

## Licence

MIT — see [LICENSE](LICENSE).
