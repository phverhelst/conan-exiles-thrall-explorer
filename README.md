# Conan Exiles — Thrall Explorer

Petit outil en Python (bibliothèque standard uniquement) qui lit une sauvegarde
Conan Exiles (`game.db`) et produit une page HTML autonome qui sert à organiser
les followers de la partie : thralls, artistes, familiers, montures, golems et
compagnons.

La page sert d'abord à choisir **quel thrall faire monter pour l'endgame**.
Chaque follower est projeté au niveau 20 (attributs attendus, avec un
écart-type), puis comparé aux autres à l'aide de ses multiplicateurs de dégâts
cachés et de ses PV par point de Vitalité. Ces valeurs varient beaucoup d'un
thrall à l'autre et le jeu ne les affiche pas. Le tableau se trie par défaut sur
une « valeur de combat au niveau 20 ». On peut filtrer par type, palier
(T1 à T4, nommés), faction, plage de niveaux ou texte libre, et basculer
l'affichage des attributs entre valeurs actuelles et valeurs projetées.

Chaque follower a une fiche : un verdict en clair (meilleur usage, rang parmi tes
combattants, niveaux et perks restants), la comparaison actuel / niveau 20 pour
la mêlée (arme de force ou d'agilité), la distance et les PV, le détail des
attributs avec leur gain attendu par niveau, le profil de référence, les perks,
le comportement, la position et la commande admin `TeleportPlayer`. Une carte
affiche la position de tous les followers, et l'export CSV porte sur la
sélection en cours.

## Utilisation

```bash
# Depuis le dossier du dépôt, jeu fermé (ou sur une copie de la sauvegarde) :
python3 -m thrall_explorer "$HOME/.steam/steam/steamapps/common/Conan Exiles/ConanSandbox/Saved/game.db" -o thralls.html
xdg-open thralls.html
```

Au premier lancement, ajoutez `--update-stats` pour télécharger la table de
référence des thralls (voir plus bas). Elle est ensuite réutilisée.

Options :

```
-o, --output FICHIER   page HTML à produire (défaut : thralls.html)
--stats FICHIER        table de référence des thralls (défaut : thrall_stats.csv)
--update-stats         télécharge la dernière version de cette table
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

## Comment le potentiel est calculé

La sauvegarde fournit les attributs actuels, les taux de croissance
(`m_ProgressionInfo`) et le niveau. Ce qu'un point d'attribut rapporte dépend
en revanche du modèle de thrall et vient des tables du jeu, qui ne sont pas dans
la sauvegarde. On le prend dans le tableur communautaire
[« Conan Thrall Stats » de Xevyr](https://docs.google.com/spreadsheets/d/1ZFwOkOq_cFQ7_-tzvcXlDxiZ8XWL5RD9zMSyPZN6Or0/edit),
dont la colonne *ID* correspond exactement au `SourceSpawnTable` de la
sauvegarde. `--update-stats` télécharge son premier onglet, qui correspond à la
version la plus récente du jeu. Ce tableur ne couvre que les humanoïdes ; les
familiers et les montures n'ont donc pas d'indicateurs de combat.

**Progression.** À chaque niveau, chaque attribut gagne un point avec une
probabilité p = taux de base 1 + croissance + bonus de nourriture, et un second
jet (taux de base 2) peut en ajouter un. Le gain attendu par niveau vaut donc
p × (1 + taux 2), soit en pratique (0,4 + croissance) × 1,4. Une régression sur
224 couples (thrall, attribut) d'une vraie sauvegarde donne 0,556 + 1,58 ×
croissance, ce qui confirme le modèle ; l'écart de pente vient des perks. Les
perks à venir (niveaux 10, 15 et 20) sont tirés au hasard et ne sont pas
projetés.

**PV.** PV = PV de base + (Vitalité − Vitalité de départ) × PV par point. Pour
les thralls sans équipement, la formule retrouve exactement les PV de la
sauvegarde ; l'excédent des autres est affiché comme bonus d'équipement.

**Dégâts.** Multiplicateur caché × (1 + attribut × bonus par point), avec la
Force pour les armes de force, l'Agilité pour les armes d'agilité et les arcs.
Les bonus qui valent pour tous les thralls (Autorité du joueur, équipement
« dégâts des followers », réglage du serveur, arme) ne changent pas le
classement et sont ignorés.

**Valeur de combat** = meilleur multiplicateur × PV / 1000, soit à peu près
« combien de dégâts le thrall inflige avant de tomber », à soins et armure
égaux. C'est un critère de tri simple et révisable, pas une simulation de
combat. Les valeurs inhabituelles de la table de référence (plus de 200 PV par
point de Vitalité) sont signalées dans la fiche.

## Limites connues

Les **perks** ne sont stockés que par leur identifiant interne (`10`, `266`,
`Freya1a`…), et les noms se trouvent dans les tables de données du jeu, pas dans
la sauvegarde. Leur effet est déjà compté dans les attributs affichés. Pour
avoir les noms, copiez `perks.example.json` en `perks.json`, complétez-le au fil
des parties en regardant les noms en jeu, et passez-le avec `--perks perks.json`.

Le **palier** est lu dans l'identifiant de la table d'apparition (`…_4_…` pour
T4). En jeu, les T4 portent un nom propre, ce que confirme la table de
référence. Les identifiants sans palier (`Forgotten_Tribe_Berserker`,
`Heirs_of_the_North_Lian`, `Teimos`…) désignent des thralls uniques à
emplacement fixe. Ils sont classés T4 et « nommés » quand la table de référence
leur donne un nom propre ; sinon (Devotee, tavernier, noms en chiffres romains)
ils restent sans palier. La page permet de filtrer par palier, sur les seuls
nommés, et par mode d'apparition (camp aléatoire ou unique). Cette déduction est
une heuristique : `classify_tier` dans `analysis.py`.

Les **noms** viennent, dans cet ordre, du nom présent dans la sauvegarde, de la
table de référence (en anglais, par exemple « Ogra the Headcleaver »), puis
d'une reconstitution à partir de la table d'apparition (par exemple
`Exile_Cook_1_Zamorian` donne « Cuisinier · Zamorienne »).

La **carte** est un nuage de points sans fond de carte. Les boutons « Miroir »
permettent de l'orienter comme la carte du jeu. Pour retrouver un follower en
jeu, le plus fiable reste la commande `TeleportPlayer X Y Z`, à taper dans la
console admin en solo ou en tant qu'administrateur du serveur. Le jeu de base
sait aussi afficher les followers sur la carte : il faut les cocher dans
l'onglet *Followers* du menu du personnage.

## Licence

MIT — voir [LICENSE](LICENSE).
