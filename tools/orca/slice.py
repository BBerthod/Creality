"""Tranche un ou plusieurs modèles pour la Creality K1."""

import argparse
import fcntl
import json
import os
import re
import subprocess
import sys
from collections import deque
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory

from build_profiles import PRESETS, PROFILES, ROOT, write_json

ORCA_BIN = "/Applications/OrcaSlicer.app/Contents/MacOS/OrcaSlicer"
DATADIR = ROOT / ".cache/orca-datadir"
DURATION_UNITS = {"d": 86400, "h": 3600, "m": 60, "s": 1}


def profile_path(category, selection):
    if selection in PRESETS[category]:
        return PROFILES / category / f"{selection}.json"
    path = Path(selection).resolve()
    if path.suffix.lower() != ".json":
        raise ValueError(f"Profil {category} inconnu ({selection}).")
    return path


def is_numeric(value):
    try:
        float(value)
    except ValueError:
        return False
    return True


def override_value(original, value):
    if isinstance(original, list):
        return [override_value(original[0], value) if original else value]
    if isinstance(original, str):
        if original.endswith("%") and is_numeric(original[:-1]):
            if not value.endswith("%") or not is_numeric(value[:-1]):
                raise ValueError("pourcentage numérique attendu")
        elif is_numeric(original) and not is_numeric(value):
            raise ValueError("nombre attendu")
        return value
    converted = json.loads(value)
    if isinstance(original, float) and type(converted) in (int, float):
        return float(converted)
    if type(converted) is not type(original):
        raise ValueError(f"type attendu : {type(original).__name__}")
    return converted


def prepare_profile(category, selection, overrides):
    path = profile_path(category, selection)
    profile = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(profile, dict) or profile.get("inherits"):
        raise ValueError(f"Un profil JSON à plat est requis ({path}).")
    if profile.get("type") != category:
        raise ValueError(f"Profil de type {category} attendu ({path}).")
    for override in overrides:
        key, separator, value = override.partition("=")
        if not separator or key not in profile:
            raise ValueError(f"Surcharge {category} invalide ({override}) : clé inconnue ou forme clé=valeur requise.")
        try:
            profile[key] = override_value(profile[key], value)
        except ValueError as error:
            raise ValueError(f"Valeur invalide pour {key} ({value}).") from error
    return path, profile


def build_command(models, process, filament, orient, copies, outdir):
    machine = PROFILES / "machine/k1-0.4.json"
    command = [
        os.environ.get("ORCA_BIN", ORCA_BIN),
        "--datadir", str(DATADIR),
        "--load-settings", f"{machine};{process}",
        "--load-filaments", str(filament),
        "--arrange", "1",
        "--slice", "0",
        "--export-statistics",
        "--outputdir", str(outdir),
    ]
    command.extend(["--orient", "1" if orient == "auto" else "0"])
    if orient == "largest-face":
        command.append("--ground-largest-face")
    if orient != "auto":
        command.extend(["--allow-rotations=false", "--align-to-y-axis=false"])
    if copies > 1 and any(model.suffix.lower() == ".3mf" for model in models):
        # Orca refuses --clone-objects whenever any input is a 3MF project.
        models = models * copies
    elif copies > 1:
        command.extend(["--clone-objects", ",".join([str(copies)] * len(models))])
    return command + [str(model) for model in models]


def read_statistics(gcode):
    statistics = gcode.with_suffix(".statistics.json")
    try:
        summary = json.loads(statistics.read_text(encoding="utf-8"))["summary"]
        return {
            "duration_seconds": round(float(summary["time"])),
            "filament_grams": float(summary["weight"]),
            "filament_meters": sum(float(item["length"]) for item in summary["filaments"]) / 1000,
            "layers": int(summary["layer_count"]),
        }
    except (OSError, ValueError, TypeError, KeyError):
        return read_gcode_statistics(gcode)


def read_gcode_statistics(gcode):
    # Orca writes these comments near the footer, before the configuration block.
    fields = {}
    pattern = re.compile(
        r"^; (estimated printing time \(normal mode\)|total layers count|"
        r"total filament used \[g\]|filament used \[(?:g|mm)\])\s*=\s*(.+)"
    )
    with gcode.open(encoding="utf-8", errors="replace") as stream:
        for line in stream:
            if match := pattern.match(line):
                fields[match[1]] = match[2].strip()

    duration = fields.get("estimated printing time (normal mode)", "")
    parts = re.findall(r"(\d+)\s*([dhms])", duration)
    weight = fields.get("total filament used [g]") or fields.get("filament used [g]")
    length = fields.get("filament used [mm]")
    layers = fields.get("total layers count")
    return {
        "duration_seconds": sum(int(value) * DURATION_UNITS[unit] for value, unit in parts) if parts else None,
        "filament_grams": sum(map(float, weight.split(","))) if weight else None,
        "filament_meters": sum(map(float, length.split(","))) / 1000 if length else None,
        "layers": int(layers) if layers else None,
    }


def file_versions(directory):
    versions = {}
    for pattern in ("*.gcode", "*.statistics.json"):
        for path in directory.glob(pattern):
            info = path.stat()
            versions[path] = (info.st_ino, info.st_size, info.st_mtime_ns)
    return versions


@contextmanager
def lock_output(directory):
    directory_fd = os.open(directory, os.O_RDONLY)
    try:
        try:
            fcntl.flock(directory_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise ValueError(f"Un tranchage utilise déjà ce dossier ({directory}).") from error
        yield
    finally:
        os.close(directory_fd)


def print_results(results, as_json):
    if as_json:
        print(json.dumps(results, ensure_ascii=False, indent=4))
        return
    for result in results:
        print(result["gcode"])
        duration = result["duration_seconds"]
        if duration is not None:
            hours, seconds = divmod(duration, 3600)
            minutes, seconds = divmod(seconds, 60)
            duration = f"{hours} h {minutes:02} min {seconds:02} s" if hours else f"{minutes} min {seconds:02} s"
        weight, length, layers = (result[key] for key in ("filament_grams", "filament_meters", "layers"))
        print(
            f"Durée estimée : {duration if duration is not None else 'indisponible'} | "
            f"{f'{weight:.2f} g' if weight is not None else 'masse indisponible'} | "
            f"{f'{length:.3f} m' if length is not None else 'longueur indisponible'} | "
            f"{f'{layers} couches' if layers is not None else 'couches indisponibles'}"
        )


def run_orca(command):
    with TemporaryDirectory(prefix="orca-slice-") as directory:
        log_path = Path(directory) / "orca.log"
        command = [command[0], "--debug", "2", "--logfile", str(log_path), *command[1:]]
        run = subprocess.run(command, check=False, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace")
        tail = deque(maxlen=30)
        if run.returncode and log_path.is_file():
            with log_path.open(encoding="utf-8", errors="replace") as stream:
                tail.extend(line.rstrip("\n") for line in stream)
        tail.extend(run.stdout.splitlines())
        return run.returncode, tail


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("models", metavar="MODÈLE", nargs="+", type=Path)
    parser.add_argument("--process", required=True, metavar="PROFIL")
    parser.add_argument("--filament", required=True, metavar="PROFIL")
    parser.add_argument("--orient", choices=("keep", "auto", "largest-face"), default="keep")
    parser.add_argument("--set", dest="process_overrides", action="extend", nargs="+", default=[], metavar="CLÉ=VALEUR")
    parser.add_argument("--fset", dest="filament_overrides", action="extend", nargs="+", default=[], metavar="CLÉ=VALEUR")
    parser.add_argument("--copies", type=int, default=1)
    parser.add_argument("--outdir", type=Path, metavar="DOSSIER")
    parser.add_argument("--json", action="store_true", help="afficher les résultats au format JSON")
    args = parser.parse_args(argv)
    try:
        if args.copies < 1:
            raise ValueError("--copies doit être supérieur ou égal à 1.")
        models = [path.resolve() for path in args.models]
        for model in models:
            if not model.is_file():
                raise ValueError(f"Modèle introuvable ({model}).")
        process, process_data = prepare_profile("process", args.process, args.process_overrides)
        filament, filament_data = prepare_profile("filament", args.filament, args.filament_overrides)
        outdir = (args.outdir or Path("out") / datetime.now().strftime("%Y%m%d-%H%M%S")).resolve()
        outdir.mkdir(parents=True, exist_ok=True)
        with lock_output(outdir):
            return slice_models(args, models, outdir, process, process_data, filament, filament_data)
    except (OSError, ValueError) as error:
        parser.error(str(error))


def slice_models(args, models, outdir, process, process_data, filament, filament_data):
    process_output = outdir / "process.override.json" if args.process_overrides else process
    filament_output = outdir / "filament.override.json" if args.filament_overrides else filament
    if any(";" in str(path) for path in (process_output, filament_output, PROFILES)):
        raise ValueError("OrcaSlicer réserve le point-virgule comme séparateur de chemins de profils.")
    for path, data, overrides in (
        (process_output, process_data, args.process_overrides),
        (filament_output, filament_data, args.filament_overrides),
    ):
        if overrides:
            if path.resolve() in (process.resolve(), filament.resolve()):
                raise ValueError(f"La copie de surcharge écraserait le profil source ({path}).")
            write_json(path, data)
    before = file_versions(outdir)
    command = build_command(models, process_output, filament_output, args.orient, args.copies, outdir)
    output = []
    try:
        code, output = run_orca(command)
        if code:
            raise ValueError(f"OrcaSlicer a échoué (code {code}).")
        changed = {path for path, version in file_versions(outdir).items() if version != before.get(path)}
        gcodes = sorted(path for path in changed if path.suffix == ".gcode")
        if not gcodes:
            raise ValueError("OrcaSlicer n’a produit aucun G-code.")
        results = []
        for gcode in gcodes:
            with gcode.open(encoding="utf-8", errors="replace") as stream:
                if not any(line.rstrip("\n") == "; EXECUTABLE_BLOCK_END" for line in stream):
                    raise ValueError(f"G-code vide ou tronqué ({gcode}).")
            if gcode.with_suffix(".statistics.json") in changed:
                statistics = read_statistics(gcode)
            else:
                statistics = read_gcode_statistics(gcode)
            results.append({"gcode": str(gcode), **statistics})
    except (OSError, ValueError) as error:
        print(error, file=sys.stderr)
        if output:
            print("\n".join(output), file=sys.stderr)
        return 1
    print_results(results, args.json)
    return 0


if __name__ == "__main__":
    sys.exit(main())
