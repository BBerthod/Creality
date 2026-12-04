# K1-2CD4 — journal de calibration

Une ligne par mesure, la plus récente en bas de chaque section. Les valeurs actives sont dans
`config/printer.cfg` (bloc `SAVE_CONFIG`).

## PID hotend

| Date | Cible | Kp | Ki | Kd | Remarque |
|---|---|---|---|---|---|
| avant 2026 | — | 25,013 | 2,566 | 60,966 | valeurs d'avant le changement de hotend |
| 04/12/2026 | 240 °C | 22,025 | 1,883 | 64,423 | `PID_CALIBRATE HEATER=extruder TARGET=240`, ventilateur pièce coupé, PETG chargé |

### Tenue en température sous ventilation (04/12/2026)

Coupure `Heater extruder not heating at expected rate` à la couche 2 du premier vrai plateau, quand
le ventilateur de pièce (100 %) et le latéral (`M106 P2 S178`, lu 0,91) s'allument. Test à 220 °C,
sans impression : à l'arrêt ~25 % de puissance ; ventilateur de pièce seul ~62 % ; avec le latéral,
100 % continu et la buse ne remonte pas. Cause : **chaussette silicone absente** sur le hotend neuf.
Chaussette posée : 51 % en moyenne, 70 % au plus, écart ≤ 2,7 °C sur 45 min d'impression avec les deux
ventilateurs. Profil PLA inchangé (latéral conservé).

## Plateau

Régulation `watermark` d'origine Creality : pas de PID à calibrer.

| Date | Mesure | Valeur | Remarque |
|---|---|---|---|
| 04/12/2026 | maillage 5×5 (auto-calibration écran) | +0,69 mm (avant) à −0,32 mm (arrière) | dévers ~1,0 mm, régulier en X ; sous la tolérance Creality de 3 mm |

## Input shaping

| Date | Axe | Shaper | Fréquence | Remarque |
|---|---|---|---|---|
| 04/12/2026 | X | ei | 67,8 Hz | auto-calibration écran après remise à zéro |
| 04/12/2026 | Y | ei | 67,8 Hz | idem ; valeur identique à X, à remesurer |
| 04/12/2026 | Y | **mzv** | **56,4 Hz** | `TEST_RESONANCES_GRAPHS` : pic unique et net à 54 Hz (PSD ~1,4e5). Klipper recommande zv 54,2 Hz (vibr. 0,4 %, accel ≤ 11 400) ; mzv retenu pour sa tolérance (vibr. 0 %, accel ≤ 9 400) |
| 04/12/2026 | X | **ei** | **67,8 Hz** (inchangé) | deux mesures concordantes : pic propre de X à 67,5 Hz mais faible (PSD ~2,3e3, 60× moins que Y) ; la somme XYZ est dominée par un résidu Y/Z vers 115-123 Hz. Recommandation Klipper (ei 45,6 Hz, accel ≤ 3 900) écartée car calculée sur ce spectre pollué. Accéléromètre vérifié vivant sur X |

Courroies (`BELTS_SHAPER_CALIBRATION`, 04/12/2026) : similarité 97,1 %, pics A et B à ~54 Hz,
écart 0,1 Hz, amplitude B +10,7 %, aucun pic orphelin. Tension équilibrée, rien à régler.

À confirmer par une tour de ringing (impression).

## Première couche et Z offset

| Date | Filament | Profil | Résultat |
|---|---|---|---|
| 04/12/2026 | CR-PETG | standard / petg (250 °C, plateau 70 °C) | rien de déposé : buse bouchée après six mois d'arrêt, nettoyée à la main |
| 04/12/2026 | Hyper PLA blanc | standard / pla (220 °C, plateau 55 °C) | « nickel » à l'œil sur les cinq carrés (coins et centre) : Z offset d'usine conservé, dévers de 1 mm compensé par le maillage, pas de recalage de la courroie Z |

## Extrusion

À mesurer (100 mm demandés).
