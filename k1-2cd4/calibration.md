# K1-2CD4 — journal de calibration

Une ligne par mesure, la plus récente en bas de chaque section. Les valeurs actives sont dans
`config/printer.cfg` (bloc `SAVE_CONFIG`).

## PID hotend

| Date | Cible | Kp | Ki | Kd | Remarque |
|---|---|---|---|---|---|
| avant 2026 | — | 25,013 | 2,566 | 60,966 | valeurs d'avant le changement de hotend |
| 04/12/2026 | 240 °C | 22,025 | 1,883 | 64,423 | `PID_CALIBRATE HEATER=extruder TARGET=240`, ventilateur pièce coupé, PETG chargé |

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

## Z offset

À mesurer.

## Extrusion

À mesurer (100 mm demandés).
