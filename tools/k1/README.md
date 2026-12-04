# k1

CLI Creality K1 via Moonraker. Python 3.14 et `requests` sont requis. Le Mac doit être autorisé par `trusted_clients` dans Moonraker.

Lancer `./k1.py --help`. Dans les commandes ci-dessous, `k1` désigne `./k1.py`.

| Commande | Fonction |
| --- | --- |
| `k1 info` | Versions et état de Klipper. |
| `k1 status` | Impression, fichier, progression, durées, couches et températures. |
| `k1 files` | Fichiers G-code, du plus récent au plus ancien. |
| `k1 upload FICHIER [--start]` | Envoyer un G-code et éventuellement lancer l’impression. |
| `k1 start NOM` | Imprimer un fichier présent sur la K1. |
| `k1 pause` / `k1 resume` | Mettre en pause ou reprendre. |
| `k1 cancel --yes` | Confirmer l’annulation de l’impression. |
| `k1 gcode "SCRIPT"` | Exécuter un script G-code. |
| `k1 snapshot [-o CHEMIN]` | Enregistrer un JPEG, par défaut `./snapshot-AAAAMMJJ-HHMMSS.jpg`. |
| `k1 history [-n 10]` | Consulter les dernières impressions. |
| `k1 spool [ID]` | Afficher ou sélectionner la bobine active via Spoolman. |
| `k1 wait [--interval 30] [--timeout 0] [--start-window 120]` | Détecter puis suivre une impression. Délais en secondes. |

`upload --start` téléverse le fichier, vérifie que l’imprimante est disponible, puis lance l’impression. Si le contrôle refuse le démarrage, le fichier reste sur la K1 et la commande signale le refus.

`wait` doit observer une impression en cours ou en pause dans la fenêtre `--start-window` (120 secondes par défaut). Si la fenêtre expire, la commande renvoie le code 1. Les états de fin sont pris en compte après cette première détection. `--timeout` fixe le délai maximal pour l’ensemble de la commande et vaut 0 par défaut pour désactiver cette limite globale.

`--json` fonctionne avant ou après la sous-commande. `wait` émet un objet JSON par ligne de suivi. Les erreurs vont sur stderr, en JSON avec `--json`.

- `K1_HOST` vaut `192.168.1.133` par défaut.
- `K1_MOONRAKER_PORT` vaut `7125` par défaut.
- `K1_CAMERA_URL` vaut `http://<K1_HOST>:8080/?action=snapshot` par défaut.
- `K1_TIMEOUT` vaut `10` secondes par défaut pour les requêtes HTTP.

Codes de sortie — `0` succès, `1` erreur ou refus, `2` imprimante injoignable (5 échecs consécutifs avec `wait`), `3` Klipper indisponible, `4` délai de `wait` dépassé.
