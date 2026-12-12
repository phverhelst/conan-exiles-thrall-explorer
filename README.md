# Conan Exiles — Thrall Explorer

Petit outil en Python (bibliothèque standard uniquement) qui lit une sauvegarde
Conan Exiles (`game.db`) et produit une page HTML autonome qui sert à organiser
les followers de la partie : thralls, artistes, familiers, montures, golems et
compagnons.

La page permet de trier et de filtrer les followers par type, faction, niveau
ou texte libre, et de comparer les sept attributs (les cases sont colorées selon
la valeur). Chaque follower a une fiche détaillée : niveau, XP, points de vie,
attributs avec leur base, leur croissance et le bonus de nourriture, perks,
tactique, position et maison assignée. La fiche propose aussi la commande admin
`TeleportPlayer` pour aller directement jusqu'au follower. Un portrait-robot est
dessiné à partir des paramètres de morphologie, et une carte affiche la position
de tous les followers, avec les constructions en fond. L'export CSV porte sur la
sélection en cours.

## Utilisation

```bash
# Depuis le dossier du dépôt, jeu fermé (ou sur une copie de la sauvegarde) :
python3 -m thrall_explorer "$HOME/.steam/steam/steamapps/common/Conan Exiles/ConanSandbox/Saved/game.db" -o thralls.html
xdg-open thralls.html
```

Options :

```
-o, --output FICHIER   page HTML à produire (défaut : thralls.html)
--json FICHIER         exporte aussi les données extraites en JSON
--perks FICHIER        JSON {identifiant: nom} pour afficher le nom des perks
```

Le programme copie la base (avec ses fichiers `-wal`/`-shm` éventuels) dans un
répertoire temporaire et l'ouvre en lecture seule. Il n'écrit jamais dans la
sauvegarde. Sur l'Île de Siptah, la sauvegarde s'appelle `dlc_siptah.db`.

## Ce que contient la sauvegarde

`game.db` est une base SQLite. Les followers sont les objets qui possèdent un
composant thrall (`…ThrallComponent_C.ThrallInfo` dans la table `properties`).

| Source | Contenu utilisé |
|---|---|
| `properties` | nom personnalisé (`ThrallName`, `PetName`), table d'apparition (`SourceSpawnTable` → faction, rôle, palier, race), progression (`m_ProgressionInfo` : base, croissance, bonus de nourriture), perks (`m_OwnedPerks`), XP, tactique, comportement, propriétaire, maison (`SavedHomeLocation`), morphologie (`CharacterLayout`) |
| `character_stats` (`stat_type = 0`) | valeurs effectives : 1 = PV, 4 = niveau, 14 = Vitalité, 15 = Ténacité (Grit), 16 = Encombrement, 17 = Force, 18 = Précision, 19 = Agilité, 20 = Survie |
| `actor_position` | position actuelle et classe de l'acteur |
| `characters`, `guilds` | noms des propriétaires |

Les blobs de `properties` commencent par un en-tête de 12 octets (version
`0x20c` pour UE5, `0x1ff` pour les blobs UE4 qui n'ont pas été réécrits depuis
la migration du jeu), suivi soit d'une valeur brute, soit d'une liste de
propriétés « taggées » Unreal. Le module `thrall_explorer/uprops.py` décode les
deux formats. Il saute proprement les types qu'il ne connaît pas, grâce à la
taille déclarée de chaque balise.

La correspondance entre les identifiants de statistiques et les attributs a été
établie en deux temps. Le wiki officiel de Funcom (« Thralls/Pets progression
system ») donne l'ordre des noms internes. Une corrélation avec les données de
progression de chaque follower l'a ensuite confirmée.

## Limites connues

Les **perks** ne sont stockés que par leur identifiant interne (`10`, `266`,
`Freya1a`…), et les noms se trouvent dans les tables de données du jeu, pas dans
la sauvegarde. Leur effet est déjà compté dans les attributs affichés. Pour
avoir les noms, copiez `perks.example.json` en `perks.json`, complétez-le au fil
des parties en regardant les noms en jeu, et passez-le avec `--perks perks.json`.

Le **portrait** est une approximation stylisée : il reprend la race, le sexe, la
forme du visage, la coiffure et les teintes, mais ce n'est pas le modèle 3D du
jeu. Les index de teinte dépendent de palettes propres à chaque race, qui ne se
trouvent pas dans la sauvegarde.

Les **noms** des thralls sans nom personnalisé sont reconstitués à partir de la
table d'apparition (par exemple `Exile_Cook_1_Zamorian` donne « Cuisinier ·
Zamorienne »). Les thralls nommés affichent leur identifiant de table.

La **carte** est un nuage de points sans fond de carte. Les boutons « Miroir »
permettent de l'orienter comme la carte du jeu. Pour retrouver un follower en
jeu, le plus fiable reste la commande `TeleportPlayer X Y Z`, à taper dans la
console admin en solo ou en tant qu'administrateur du serveur. Le jeu de base
sait aussi afficher les followers sur la carte : il faut les cocher dans
l'onglet *Followers* du menu du personnage.

## Licence

MIT — voir [LICENSE](LICENSE).
