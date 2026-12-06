# OrcaSlicer en ligne de commande pour la Creality K1

Depuis la racine du dépôt, avec Python 3.14 dans `.venv` et OrcaSlicer 2.5.3.

```sh
.venv/bin/python tools/orca/build_profiles.py
.venv/bin/python tools/orca/inspect_model.py piece.stl --json
.venv/bin/python tools/orca/slice.py piece.stl --process standard --filament pla
.venv/bin/python tools/orca/slice.py a.stl b.stl --process draft --filament petg \
  --orient largest-face --copies 2 --set sparse_infill_density=20% \
  --fset nozzle_temperature=245 --outdir out/essai --json
```

- `build_profiles.py` aplatit les profils amont dans `profiles/k1/`. Le fichier
  `SOURCES.md` donne leurs chaînes d’héritage. Les bases Creality sont prioritaires
  quand la bibliothèque de filaments contient un homonyme.
- Procédés disponibles : `superdetail`, `fine`, `optimal`, `standard`, `draft`.
  Filaments disponibles : `pla`, `pla-silk`, `pla-matte`, `petg`. Un chemin
  vers un profil JSON complet du type voulu peut remplacer un alias.
- Tous les procédés K1 forcent une bordure extérieure de 5 mm et une vitesse
  de 40 mm/s pour la première couche et son remplissage. Le profil `pla` fixe
  la buse à 220 °C pour la première couche puis à 215 °C, et les quatre types
  de plateau à 60 °C dès la première couche.
- `--set` et `--fset` acceptent des couples `clé=valeur` pour des clés existantes.
  Les profils modifiés sont écrits dans le dossier de sortie. Une liste reçoit
  une seule valeur du même type que son premier élément.
- `keep` préserve l’orientation, `auto` laisse Orca orienter les pièces et
  `largest-face` pose les pièces sur la plus grande face de leur enveloppe.
  Orca place les pièces sur les plateaux. `--copies N` demande N exemplaires par modèle.
- `ORCA_BIN` permet de choisir le binaire Orca. Les données d’Orca vont dans
  `.cache/orca-datadir`. Par défaut, les sorties vont dans `out/AAAAMMJJ-HHMMSS`.
  Le résultat JSON est une liste, avec une entrée par G-code. Codes de sortie :
  0 pour un succès, 1 pour un échec du tranchage, 2 pour des arguments invalides.
- L’inspection suppose des coordonnées en mm et estime la masse d’une pièce
  pleine. Le volume est indicatif si le maillage est ouvert ou mal orienté.
  Les corps sont les groupes de sommets reliés par des arêtes.
  L’inspection du 3MF exige les dépendances optionnelles de Trimesh. Le STL fonctionne avec la `.venv` fournie.
- Un triangle descendant touche le plateau si ses trois sommets sont à 0,1 mm
  ou moins. Hors contact, les faces à plus de 45° de la verticale comptent
  comme surplomb. Le gabarit 220 × 220 × 250 mm est testé sur la boîte englobante
  de chaque orientation, sans recherche d’un angle dans le plan ni marge pour
  la bordure. Le classement privilégie le moindre surplomb, puis le contact.
