# K1-2CD4 — remise en route et pilotage par Claude

Plan du 04/12/2026. Objectif : une K1 remise en état après six mois d'arrêt, calibrée, et un
poste de pilotage sur le Mac qui permet à Claude de gérer seul la chaîne complète : trouver ou
concevoir le modèle, l'orienter, choisir le profil, trancher, lancer, surveiller, consigner.

## État constaté (relevés de la session)

| Point | Valeur |
|---|---|
| Machine | K1 de base, carte CR4CU220812S11, IP 192.168.1.133 (nom `K1-2CD4`) |
| Firmware | stock 1.3.3.46 (18/11/2024), root officiel actif |
| Dernier firmware | 1.3.5.22 (09/07/2026) : flux vidéo sécurisé, ventilateur pièce. Rien d'utile ici, et un retour signale la caméra perdue dans Fluidd |
| Accès | SSH par clé dédiée `~/.ssh/k1_2cd4` (ECDSA : Dropbear 2019.78 refuse l'ed25519) |
| Mémoire | 209 Mo de RAM, 3,5 Go libres sur `/usr/data` |
| Services | Klipper, caméra (mjpg-streamer sur :8080), interface Creality (:80), Creality Print (:9999), et depuis le 04/12 Moonraker (:7125), Fluidd (:4408), KAMP, M600, macros utiles, improved shapers, save Z-offset |
| Moonraker | `trusted_clients` limité à la K1 et au Mac (192.168.1.191), Spoolman branché, caméra déclarée. Config versionnée dans `config/` |
| Incompatibilité | le Klipper Creality plante sur `MINIMUM_CRUISE_RATIO` : `accel_to_decel_enable` forcé à 0 dans les profils de procédé |
| Internet depuis la K1 | oui ; `git`, `curl`, `python3` présents |
| Hotend | upgrade installé ; PID du hotend à refaire (valeurs actuelles d'avant) |
| Plateau | dévers ~1,0 mm avant-arrière après la remise à zéro, régulier en X. Sous la tolérance Creality (3 mm) : à juger sur une première couche plein plateau avant de recaler la courroie Z |
| Input shaping | `ei` à 67,8 Hz sur X et Y après l'auto-calibration : valeurs identiques, à remesurer avec improved shapers |
| Horloge | Europe/Madrid depuis la remise à zéro (mêmes règles que Zurich) |
| Root | mot de passe aléatoire dans le trousseau du Mac (`k1-2cd4-root`) ; réactiver le root à l'écran le remettrait à la valeur publique |
| Sauvegarde | `~/.k1-backups/20261204-0937-stock-1.3.3.46/`, hors du dépôt (contient le mot de passe Wi-Fi : dossier en 700, jamais versionné ni envoyé à un modèle) |

## Décisions prises

- **Rester en 1.3.3.46.** La 1.3.5.22 n'apporte rien au projet et risque la caméra dans Fluidd.
- **Helper Script de Guilouz**, pas Simple AF : Simple AF exige une sonde eddy que tu n'as pas.
  Le Helper Script n'a plus bougé depuis mai 2025, mais il couvre ce firmware (minimum 1.3.3.5).
- **Fluidd seul** (port 4408), pas Mainsail en plus : la RAM est le facteur limitant.
- **Rien de lourd sur la K1.** Spoolman, le client Obico et l'outillage tournent sur le Mac
  (Docker est installé), la K1 ne garde que Klipper, Moonraker, Nginx et la caméra.
- **Interface Creality conservée** au début (secours avec Creality Print), retirée plus tard
  si la RAM manque.

## Phase 0 — remise en état physique (toi, ~45 min, je te guide pas à pas)

Après six mois sans tourner :

1. Filament : sécher toutes les bobines entamées (PLA 4-6 h à 50 °C, PETG 55-65 °C).
2. Nettoyage : poussière dans les ventilateurs (hotend, pièce, latéral, carte mère), tiges XY
   essuyées puis film d'huile légère, vis Z graissées.
3. Mécanique : vis de la tête et du châssis, tension des courroies XY, carter d'extrudeur.
4. **Dévers du plateau** : recaler la courroie Z (procédure Creality, je te la détaille).
5. Hotend neuf : vérifier qu'il ne fuit pas après une chauffe à 250 °C (serrage à chaud).
6. Plateau PEI : eau chaude et liquide vaisselle, puis IPA.

## Phase 1 — socle logiciel sur la K1 (moi, avec deux gestes de ta part)

1. Réinitialisation usine (recommandée par Guilouz avant la première installation), puis tu
   réactives le root à l'écran, et je réinstalle la clé.
2. Helper Script : Moonraker + Nginx, Fluidd, KAMP (maillage adaptatif et purge), M600
   (changement de filament), Gcode Shell Command, réglages caméra.
3. Moonraker : `trusted_clients` limité au Mac, historique et `[update_manager]` coupés pour
   le firmware, fuseau horaire.
4. Sécurité : mot de passe root aléatoire rangé dans le trousseau du Mac, accès par clé seulement.

## Phase 2 — calibration machine (moi, à distance)

Ordre : PID hotend, PID plateau, maillage contrôlé après recalage Z, input shaping (l'accéléromètre
est intégré), Z offset, contrôle de l'extrusion (100 mm demandés, 100 mm mesurés). Chaque
valeur part dans `calibration.md`, versionné.

## Phase 3 — poste de pilotage sur le Mac

Dépôt git `~/3D` (local), avec :

- `k1` : petit outil en ligne de commande au-dessus de l'API Moonraker (état, températures,
  envoi, lancement, pause, annulation, photo de la caméra, historique, macros).
- `profiles/` : profils OrcaSlicer machine, procédé et filament, versionnés avec leurs valeurs
  de calibration.
- `models/` : bibliothèque des modèles (source, licence, orientation retenue, réglages, résultat).
- `config/` : copie de `printer_data/config` tirée par SSH avant chaque modification.
- `journal/` : une fiche par impression (modèle, profil, durée, filament, photo, réussite ou non).
- OrcaSlicer, piloté en ligne de commande (orientation, disposition, tranchage, estimation).
- Spoolman (Docker) : stock de bobines, décompté par Moonraker à chaque impression.
- Obico auto-hébergé (Docker) : détection de ratés par IA sur le flux de ta caméra.
- Mobileraker sur ton Pixel : notifications de fin et d'erreur.
- Un skill Claude `k1-print` qui fixe la procédure et les garde-fous ci-dessous, pour que
  n'importe quelle session sache piloter l'imprimante.

## Phase 4 — chaîne d'une impression (ce que je fais à chaque fois)

1. **Source** : Printables, MakerWorld, Thingiverse (téléchargement après ton accord), ou
   conception paramétrique (build123d) pour une pièce sur mesure.
2. **Analyse du modèle** : dimensions, parois trop fines, surplombs, ponts, surfaces planes.
3. **Orientation** : la plus grande face plane au plateau, surplombs sous 45-50° sans support
   si possible, **efforts dans le plan des couches** (une pièce casse entre deux couches, pas
   dans une couche), trous ronds verticaux, face visible en haut ou sur les côtés, couture
   cachée dans un angle. L'orientation automatique d'Orca sert de point de départ, pas de verdict.
4. **Matière et profil** : PLA pour le décoratif, PETG pour le fonctionnel et la chaleur,
   ASA pour l'extérieur, TPU pour le souple. Parois, remplissage et hauteur de couche selon
   l'usage (voir § Profils).
5. **Tranchage** et contrôle de l'aperçu (image lue par un agent de vision), durée et grammes.
6. **Avant le lancement** : photo du plateau (vide ?), bobine chargée cohérente avec Spoolman,
   quantité suffisante, température de la pièce.
7. **Pendant** : Obico surveille, je contrôle la première couche à la caméra, pause si raté.
8. **Après** : notification, fiche au journal, bobine décomptée, ajustement du profil si besoin.

## Profils

- Base : profil système OrcaSlicer « Creality K1 (0.4 nozzle) ».
- Procédés : `Fin 0.12`, `Qualité 0.16`, `Standard 0.20`, `Brouillon 0.28`, et un
  `Fonctionnel` (4 parois, 5 couches dessus et dessous, gyroïde 30-40 %).
- Filaments : un profil par bobine réelle, calibré dans l'ordre d'Orca (température, débit,
  pressure advance, débit volumétrique max, rétraction). Le PLA Silk or vient en premier.
- Mode silencieux pour la nuit (accélérations réduites).

## Garde-fous

- **La limite physique** : personne ne vide le plateau à ma place. Une impression ne part que
  si la photo montre un plateau vide, et tu restes celui qui retire les pièces. File d'attente
  possible, mais un lancement à la fois.
- Au début, je te demande ton accord avant chaque lancement ; on passera en lancement
  autonome quand les profils seront éprouvés.
- Pause seule si raté visible ; annulation après ton accord.
- **Caméra et première couche** (04/12/2026) : pendant la couche, le plateau est au ras de
  l'objectif (vue rasante, surexposée) et la photo n'apprend rien ; on juge plateau descendu, en
  fin d'impression, avant le retrait de la pièce. Établi sur deux cas comparés aux photos de Billy
  (test PETG où rien n'était déposé ; plateau A du 04/12, clips partis en spaghetti) : elle voit
  un plateau vide ou non, la présence et la forme générale d'une pièce, un amas de spaghetti, la
  ligne de purge. Elle ne voit pas la surface, les lignes de couches, le stringing fin, un coin
  relevé, la première couche, ni l'état de petites pièces (2 cm) noyées dans des fils : en PLA
  blanc l'image sature. Ces points se jugent à l'œil ou sur une photo de Billy.
- **« Terminé » n'est pas « réussi »** : une impression qui va au bout sans arrêt de Klipper peut
  avoir raté (plateau A : organiseur bon, six clips en spaghetti). Le verdict vient de la photo de
  fin et de l'avis de Billy, jamais du seul suivi de température.
- **Adhérence des petites pièces** : `auto_brim` n'a mis aucune bordure aux clips du plateau A
  (43 mm² au sol, 10 mm de haut, plateau à 55 °C) et les six ont décroché. Toute pièce à petite
  base ou plus haute que large reçoit une bordure forcée (`brim_type=outer_only`, 5 mm) ; plateau
  PLA à 60 °C et première couche à 40 mm/s tant que l'adhérence n'est pas éprouvée. Plateau lavé à
  l'eau chaude et au liquide vaisselle avant une impression de petites pièces.
- **Fin de bobine et changement de bobine** (05/12/2026) : le capteur n'a pas vu la fin de la
  Hyper PLA blanche (bout probablement retenu au moyeu) ; la rehausse a fini « terminée » à vide, et
  le reste de filament coincé derrière les roues a ensuite empêché le PLA noir de passer
  (impression annulée à 44 min). À chaque changement de bobine : buse à 220 °C, pousser jusqu'à ce
  que la nouvelle couleur coule franchement (~100 mm), avant tout lancement. Pas de longue
  rétraction en fin d'impression : elle favorise la remontée de chaleur et les bouchons.
- **Poids des bobines** : un poids restant estimé dans Spoolman ne vaut rien (la blanche affichait
  416 g en se vidant). Une bobine se pèse à l'entrée, et un plateau ne part que si le restant
  couvre ses grammes avec 20 % de marge.
- **Surveillance pendant l'impression** : relevé de Moonraker chaque minute, bilan et photo toutes
  les 10 min, lecture de la photo dès ~1 cm de hauteur. Klipper compte le filament commandé, pas
  celui qui sort : un défaut d'alimentation ne se voit qu'à la photo, ou peut-être à la puissance
  de chauffe (à confirmer).
- **Lancement depuis l'écran** : l'impression échappe au suivi de Moonraker (`print_stats` et
  l'historique ne bougent pas ; seul `idle_timeout` passe à `Printing`). Lancer depuis le Mac
  (`k1`) pour garder suivi, historique et décompte Spoolman.
- **Licences des modèles** : le dépôt est public. Un modèle téléchargé reste dans `.cache/downloads/`
  (ignoré par git) ; seul un modèle sous licence qui autorise la redistribution (CC BY, CC BY-SA,
  CC0) peut entrer dans `models/`, avec l'attribution. Les licences « Standard Digital File »,
  ND ou NC sans partage n'y entrent jamais.
- **PLA couvercle fermé** : risque de remontée de chaleur et de bouchon. Couvercle retiré ou
  surélevé (cales) pour le PLA ; fermé pour le PETG.
- **Après plus d'un mois d'arrêt** : purge à la main avant la première impression. Le 04/12/2026,
  un bouchon dans la buse a fait tourner tout un test dans le vide (523 mm poussés, rien de déposé).
- Sauvegarde de la configuration avant toute modification de `printer.cfg`.
- K1 jamais exposée à Internet ; accès extérieur plus tard par Tailscale.
- Recommandés : détecteur de fumée au-dessus de la machine, prise connectée pilotée par
  Moonraker (coupure à distance et en fin d'impression).

## Maintenance suivie par Claude

À partir des heures d'impression de Moonraker : rappel des tiges XY toutes les 50-100 h, vis Z
et courroies chaque mois, buse à contrôler toutes les 200-300 h ou après un bourrage.
