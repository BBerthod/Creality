"""Aplatit les profils OrcaSlicer de la Creality K1."""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
UPSTREAM = ROOT / ".cache/orca-upstream/resources/profiles"
PROFILES = ROOT / "profiles/k1"
PRINTER = "Creality K1 (0.4 nozzle)"
PRESETS = {
    "machine": {"k1-0.4": PRINTER},
    "process": {
        "superdetail": f"0.08mm SuperDetail @{PRINTER}",
        "fine": f"0.12mm Fine @{PRINTER}",
        "optimal": f"0.16mm Optimal @{PRINTER}",
        "standard": f"0.20mm Standard @{PRINTER}",
        "draft": f"0.24mm Draft @{PRINTER}",
    },
    "filament": {
        "pla": "Generic PLA @Creality K1-all",
        "pla-silk": "Generic PLA Silk @Creality K1-all",
        "pla-matte": "Generic PLA Matte @Creality K1-all",
        "petg": "Generic PETG @Creality K1-all",
    },
}


def index_profiles(*directories):
    index = {}
    for directory in directories:
        names = set()
        for path in sorted(directory.rglob("*.json")):
            try:
                profile = json.loads(path.read_text(encoding="utf-8"))
                name = profile["name"]
            except (ValueError, KeyError, TypeError) as error:
                raise ValueError(f"Profil amont invalide dans {path} ({error})") from error
            if name in names:
                raise ValueError(f"Profil amont en double dans {directory} ({name})")
            names.add(name)
            # Creality base presets take precedence over library presets with the same name.
            index.setdefault(name, profile)
    return index


def flatten_profile(index, name, chain=()):
    if name in chain:
        raise ValueError(f"Cycle d’héritage : {' → '.join((*chain, name))}")
    if name not in index:
        description = "Parent introuvable" if chain else "Profil introuvable"
        raise ValueError(f"{description} : {' → '.join((*chain, name))}")

    profile = index[name]
    if parent := profile.get("inherits"):
        settings, ancestors = flatten_profile(index, parent, (*chain, name))
    else:
        settings, ancestors = {}, ()
    settings.update(profile)
    settings.pop("inherits", None)
    return settings, (*ancestors, name)


def write_json(path, data):
    path.write_text(
        json.dumps(data, ensure_ascii=False, sort_keys=True, indent=4) + "\n",
        encoding="utf-8",
    )


def build_profiles(upstream=UPSTREAM, output=PROFILES):
    documents = {}
    sources = ["# Sources des profils K1", "", "OrcaSlicer v2.5.3. Les chaînes vont du parent racine au profil final.", ""]
    for category, presets in PRESETS.items():
        directories = [upstream / "Creality" / category]
        if category == "filament":
            directories.append(upstream / "OrcaFilamentLibrary" / category)
        index = index_profiles(*directories)
        for slug, name in presets.items():
            settings, chain = flatten_profile(index, name)
            settings["from"] = "User"
            if category == "machine":
                settings["layer_change_gcode"] += (
                    "\nSET_PRINT_STATS_INFO TOTAL_LAYER={total_layer_count} CURRENT_LAYER={layer_num + 1}"
                )
            else:
                settings["compatible_printers"] = [PRINTER]
            if category == "process":
                # The Creality Klipper fork crashes on MINIMUM_CRUISE_RATIO.
                settings.update({
                    "accel_to_decel_enable": "0",
                    "brim_type": "outer_only",
                    "brim_width": "5",
                    "initial_layer_speed": "40",
                    "initial_layer_infill_speed": "40",
                })
            if category == "filament" and slug == "pla":
                settings["nozzle_temperature"] = ["215"]
                settings["nozzle_temperature_initial_layer"] = ["220"]
                for plate in ("cool", "eng", "hot", "textured"):
                    settings[f"{plate}_plate_temp"] = ["60"]
                    settings[f"{plate}_plate_temp_initial_layer"] = ["60"]
            path = Path(category) / f"{slug}.json"
            documents[path] = settings
            sources.append(f"- `{path.as_posix()}` — {' → '.join(chain)}")

    for path, settings in documents.items():
        target = output / path
        target.parent.mkdir(parents=True, exist_ok=True)
        write_json(target, settings)
    (output / "SOURCES.md").write_text("\n".join(sources) + "\n", encoding="utf-8")
    return len(documents)


if __name__ == "__main__":
    try:
        count = build_profiles()
    except (OSError, ValueError) as error:
        sys.exit(f"Impossible de générer les profils OrcaSlicer : {error}")
    print(f"{count} profils générés dans {PROFILES}")
