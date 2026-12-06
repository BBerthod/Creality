#!/usr/bin/env python3
"""Piloter une Creality K1 via Moonraker."""

import argparse
import json
import math
import os
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

import requests

STATUS_PATH = (
    "/printer/objects/query?print_stats&virtual_sdcard&display_status"
    "&extruder&heater_bed&toolhead&fan&webhooks"
)
WATCH_PATH = "/printer/objects/query?print_stats&virtual_sdcard&gcode_move&extruder&webhooks"
STATE_LABELS = {
    "standby": "en veille",
    "printing": "en cours",
    "paused": "en pause",
    "complete": "terminée",
    "completed": "terminée",
    "cancelled": "annulée",
    "error": "en erreur",
    "interrupted": "interrompue",
    "in_progress": "en cours",
    "klippy_shutdown": "Klipper arrêté",
    "klippy_disconnect": "Klipper déconnecté",
    "server_exit": "Moonraker arrêté",
}


class K1Error(Exception):
    def __init__(self, message, code=1):
        super().__init__(message)
        self.code = code


def remaining_time(deadline):
    if deadline is None:
        return math.inf
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise K1Error("Délai d’attente dépassé.", 4)
    return remaining


class Client:
    def __init__(self, session):
        self.session = session
        host = os.getenv("K1_HOST", "192.168.1.133")
        try:
            port = int(os.getenv("K1_MOONRAKER_PORT", "7125"))
            if not 1 <= port <= 65535:
                raise ValueError
        except ValueError:
            raise K1Error("K1_MOONRAKER_PORT doit être un port entre 1 et 65535.") from None
        try:
            self.timeout = float(os.getenv("K1_TIMEOUT", "10"))
            if not math.isfinite(self.timeout) or self.timeout <= 0:
                raise ValueError
        except ValueError:
            raise K1Error("K1_TIMEOUT doit être un nombre positif de secondes.") from None
        self.base_url = f"http://{host}:{port}"
        self.camera_url = os.getenv("K1_CAMERA_URL", f"http://{host}:8080/?action=snapshot")

    def request(self, method, url, *, deadline=None, **kwargs):
        timeout = min(self.timeout, remaining_time(deadline))
        try:
            return self.session.request(method, url, timeout=timeout, **kwargs)
        except requests.Timeout as exc:
            raise K1Error("Imprimante injoignable (délai HTTP dépassé).", 2) from exc
        except requests.ConnectionError as exc:
            raise K1Error("Imprimante injoignable (échec de connexion).", 2) from exc
        except requests.RequestException as exc:
            raise K1Error(f"Échec de la requête HTTP ({exc}).") from exc

    def moonraker_payload(self, method, path, *, deadline=None, **kwargs):
        response = self.request(method, self.base_url + path, deadline=deadline, **kwargs)
        try:
            payload = response.json()
        except ValueError:
            payload = None
        if isinstance(payload, dict) and isinstance(payload.get("error"), dict):
            message = payload["error"].get("message") or "erreur sans détail"
            raise K1Error(f"Moonraker — {message}")
        if not response.ok:
            raise K1Error(f"Moonraker a répondu avec le code HTTP {response.status_code}.")
        return payload

    def api(self, method, path, *, deadline=None, **kwargs):
        payload = self.moonraker_payload(method, path, deadline=deadline, **kwargs)
        if isinstance(payload, dict) and "result" in payload:
            return payload["result"]
        raise K1Error("Réponse Moonraker invalide (résultat absent).")

    def upload_file(self, filename, source):
        payload = self.moonraker_payload("POST", "/server/files/upload", data={"root": "gcodes"},
                                         files={"file": (filename, source, "application/octet-stream")})
        item = payload.get("item") if isinstance(payload, dict) else None
        path = item.get("path") if isinstance(item, dict) else None
        if not isinstance(path, str) or not path:
            raise K1Error("Réponse Moonraker invalide (chemin du fichier absent).")
        return payload

    def require_ready(self):
        state = self.api("GET", "/server/info").get("klippy_state", "inconnu")
        if state != "ready":
            raise K1Error(f"Klipper n’est pas prêt ({state}).", 3)

    def printer_status(self, path=STATUS_PATH, *, deadline=None):
        try:
            objects = self.api("GET", path, deadline=deadline)["status"]
        except K1Error as error:
            if error.code != 1:
                raise
            # Moonraker peut rester joignable alors que Klipper est arrêté.
            try:
                server = self.api("GET", "/server/info", deadline=deadline)
            except K1Error as probe_error:
                if probe_error.code == 4:
                    raise
                raise error from None
            state = server.get("klippy_state")
            if state is not None and state != "ready":
                raise K1Error(f"Klipper n’est pas prêt ({state}). {error}", 3) from error
            raise
        if "webhooks" in objects:
            check_webhooks(objects["webhooks"])
        return objects


def check_webhooks(webhooks):
    state = webhooks.get("state", "inconnu")
    if state != "ready":
        message = f"Klipper n’est pas prêt ({state})."
        if webhooks.get("state_message"):
            message += f" {webhooks['state_message']}"
        raise K1Error(message, 3)


def emit(args, data, message):
    print(json.dumps(data, ensure_ascii=False) if args.json else message, flush=True)


def date_text(timestamp):
    if timestamp is None:
        return None
    return datetime.fromtimestamp(timestamp).astimezone().isoformat(timespec="seconds")


def duration_text(seconds):
    return "inconnu" if seconds is None else str(timedelta(seconds=round(seconds)))


def state_text(state):
    return STATE_LABELS.get(state, state)


def temperature_text(value):
    return "inconnue" if value is None else f"{value:.1f} °C"


def info(client, args):
    server = client.api("GET", "/server/info")
    state = server["klippy_state"]
    printer = client.api("GET", "/printer/info") if state == "ready" else {}
    data = {
        "klippy_state": state,
        "moonraker_version": server.get("moonraker_version"),
        "klipper_version": printer.get("software_version"),
    }
    label = "prêt" if data["klippy_state"] == "ready" else data["klippy_state"]
    emit(args, data, f"Klipper {data['klipper_version'] or 'inconnu'} ({label})\n"
         f"Moonraker {data['moonraker_version'] or 'inconnu'}")


def progress_fraction(objects):
    progress = objects.get("virtual_sdcard", {}).get("progress")
    if progress is None:
        progress = objects.get("display_status", {}).get("progress", 0)
    return min(1.0, max(0.0, progress or 0.0))


def status(client, args):
    objects = client.printer_status()
    stats = objects["print_stats"]
    progress = progress_fraction(objects)
    print_duration = stats.get("print_duration", 0)
    elapsed = stats.get("total_duration", print_duration)
    remaining = print_duration * (1 - progress) / progress if progress > 0 else None
    data = {
        "state": stats["state"],
        "filename": stats.get("filename") or None,
        "progress_pct": progress * 100,
        "elapsed_seconds": elapsed,
        "remaining_seconds": remaining,
    }
    lines = [
        f"État — {state_text(data['state'])}",
        f"Fichier — {data['filename'] or 'aucun'}",
        f"Progression — {data['progress_pct']:.1f} %",
        f"Temps écoulé — {duration_text(elapsed)}",
        f"Temps restant estimé — {duration_text(remaining)}",
    ]
    layers = stats.get("info") or {}
    for key in ("current_layer", "total_layer"):
        if key in layers:
            data[key] = layers[key]
    current = layers.get("current_layer")
    total = layers.get("total_layer")
    if current is not None or total is not None:
        lines.append(f"Couche — {current if current is not None else '?'}/"
                     f"{total if total is not None else '?'}")
    for key, label in (("extruder", "Buse"), ("heater_bed", "Plateau")):
        heater = objects.get(key, {})
        actual, target = heater.get("temperature"), heater.get("target")
        data[key] = {"temperature": actual, "target": target}
        lines.append(f"{label} — {temperature_text(actual)} (cible {temperature_text(target)})")
    emit(args, data, "\n".join(lines))


def files(client, args):
    entries = client.api("GET", "/server/files/list", params={"root": "gcodes"})
    data = [
        {"name": entry["path"], "size_bytes": entry["size"], "modified": date_text(entry["modified"])}
        for entry in sorted(entries, key=lambda entry: entry["modified"], reverse=True)
    ]
    lines = [f"{entry['modified']}  {entry['size_bytes']} octets  {entry['name']}" for entry in data]
    emit(args, data, "\n".join(lines) or "Aucun fichier.")


def check_can_start(client):
    client.require_ready()
    objects = client.printer_status("/printer/objects/query?print_stats&virtual_sdcard&idle_timeout")
    state = objects["print_stats"]["state"]
    if state in {"printing", "paused"}:
        raise K1Error(f"Démarrage refusé : une impression est déjà {state_text(state)}.")
    if objects["virtual_sdcard"]["is_active"] or objects["idle_timeout"]["state"] == "Printing":
        raise K1Error("Démarrage refusé : l’imprimante est déjà en activité.")


def start_print(client, filename):
    return client.api("POST", "/printer/print/start", json={"filename": filename})


def start(client, args):
    check_can_start(client)
    result = start_print(client, args.filename)
    emit(args, result, f"Impression lancée — {args.filename}")


def upload(client, args):
    with args.file.open("rb") as source:
        result = client.upload_file(args.file.name, source)
    message = f"Fichier envoyé — {args.file.name}"
    if args.start:
        try:
            check_can_start(client)
            start_print(client, result["item"]["path"])
        except K1Error as error:
            raise K1Error(f"{message}. L’impression n’a pas été lancée : {error}", error.code) from error
        result["print_started"] = True
        message += "\nImpression lancée."
    emit(args, result, message)


def print_action(client, args):
    client.require_ready()
    result = client.api("POST", f"/printer/print/{args.command}")
    message = {
        "pause": "Impression mise en pause.",
        "resume": "Impression reprise.",
        "cancel": "Impression annulée.",
    }[args.command]
    emit(args, result, message)


def gcode(client, args):
    client.require_ready()
    result = client.api("POST", "/printer/gcode/script", json={"script": args.script})
    emit(args, result, "Script G-code exécuté.")


def save_snapshot(client, output):
    response = client.request("GET", client.camera_url)
    if not response.ok:
        raise K1Error(f"La caméra a répondu avec le code HTTP {response.status_code}.")
    if not response.content.startswith(b"\xff\xd8"):
        raise K1Error("La réponse de la caméra n’est pas une image JPEG.")
    path = output or Path(datetime.now().strftime("snapshot-%Y%m%d-%H%M%S.jpg"))
    path = path.expanduser().absolute()
    path.write_bytes(response.content)
    return path


def snapshot(client, args):
    path = save_snapshot(client, args.output)
    emit(args, {"path": str(path)}, str(path))


def history(client, args):
    result = client.api("GET", "/server/history/list", params={"limit": args.n, "order": "desc"})
    data = [
        {
            "filename": job["filename"],
            "state": job["status"],
            "duration_seconds": job.get("total_duration"),
            "filament_mm": job.get("filament_used"),
            "date": date_text(job.get("end_time") or job.get("start_time")),
        }
        for job in result["jobs"]
    ]
    lines = []
    for job in data:
        filament = job["filament_mm"]
        filament_text = "inconnu" if filament is None else f"{filament:.1f} mm"
        lines.append(f"{job['date'] or 'date inconnue'}  {job['filename']}  "
                     f"{state_text(job['state'])}  {duration_text(job['duration_seconds'])}  "
                     f"{filament_text}")
    emit(args, data, "\n".join(lines) or "Aucune impression dans l’historique.")


def spool(client, args):
    path = "/server/spoolman/spool_id"
    if args.id is None:
        result = client.api("GET", path)
    else:
        result = client.api("POST", path, json={"spool_id": args.id})
    spool_id = result["spool_id"]
    emit(args, result, "Aucune bobine active." if spool_id is None else f"Bobine active — {spool_id}")


def wait(client, args):
    started_at = time.monotonic()
    deadline = started_at + args.timeout if args.timeout else None
    start_deadline = started_at + args.start_window
    poll_deadline = min(start_deadline, deadline) if deadline is not None else start_deadline
    seen_active = False
    failures = 0
    previous = None
    delay = 0
    while True:
        try:
            if delay:
                time.sleep(min(delay, remaining_time(poll_deadline)))
            objects = client.printer_status(deadline=poll_deadline)
        except K1Error as error:
            if error.code == 4 and not seen_active and poll_deadline == start_deadline:
                raise K1Error("Aucune impression en cours.") from error
            if error.code != 2:
                raise
            failures += 1
            if failures == 5:
                raise K1Error(f"{error} Cinq échecs consécutifs.", 2) from error
        else:
            failures = 0
            state = objects["print_stats"]["state"]
            if not seen_active and state in {"printing", "paused"}:
                seen_active = True
                poll_deadline = deadline
            if seen_active:
                progress = progress_fraction(objects) * 100
                current = (state, int(progress // 10))
                if current != previous:
                    emit(args, {"state": state, "progress_pct": progress},
                         f"{state_text(state)} — {progress:.1f} %")
                    previous = current
                if state == "complete":
                    return 0
                if state in {"error", "cancelled"}:
                    raise K1Error(f"Impression {state_text(state)}.")
                if state == "standby":
                    raise K1Error("L’impression a été interrompue (impression réinitialisée).")
        delay = args.interval


def watch_reading(objects):
    stats = objects.get("print_stats", {})
    extruder = objects.get("extruder", {})
    position = objects.get("gcode_move", {}).get("gcode_position", ())
    layers = stats.get("info") or {}
    return {
        "type": "reading",
        "time": date_text(time.time()),
        "state": stats.get("state"),
        "progress_pct": progress_fraction(objects) * 100 if "virtual_sdcard" in objects else None,
        "z_mm": position[2] if len(position) >= 3 else None,
        "filament_mm": stats.get("filament_used"),
        "extruder": {key: extruder.get(key) for key in ("temperature", "target", "power")},
        **{key: layers[key] for key in ("current_layer", "total_layer") if key in layers},
    }


def read_watch_status(client, deadline):
    objects = client.printer_status(WATCH_PATH, deadline=deadline)
    reading = watch_reading(objects)
    if "webhooks" not in objects:
        check_webhooks({})
    if not isinstance(reading["state"], str):
        raise K1Error("Réponse Moonraker invalide (état de l’impression absent).")
    extruder = reading["extruder"]
    if reading["state"] == "printing" and (extruder["temperature"] is None or extruder["target"] is None):
        raise K1Error("Réponse Moonraker invalide (température ou cible de la buse absente).")
    measures = (reading["z_mm"], reading["filament_mm"], *extruder.values())
    if any(value is not None and not math.isfinite(value) for value in measures):
        raise K1Error("Réponse Moonraker invalide (mesure non finie).")
    return reading


def watch_summary_text(summary):
    def measure(value, unit):
        return "inconnu" if value is None else f"{value:.1f} {unit}"

    extruder = summary["extruder"]
    lines = [summary["time"], state_text(summary["state"]) or "état inconnu",
             f"Progression — {measure(summary['progress_pct'], '%')}"]
    current, total = summary.get("current_layer"), summary.get("total_layer")
    if current is not None or total is not None:
        lines.append(f"Couche — {current if current is not None else '?'}/"
                     f"{total if total is not None else '?'}")
    lines.extend([
        f"Z — {measure(summary['z_mm'], 'mm')}",
        f"Filament poussé — {measure(summary['filament_mm'], 'mm')}",
        f"Buse — {temperature_text(extruder['temperature'])} (cible {temperature_text(extruder['target'])})",
    ])
    power = extruder["power"]
    lines.append("Puissance (moy./min/max) — " + ("inconnue" if power is None else
                 f"{power['mean']:.3f}/{power['min']:.3f}/{power['max']:.3f}"))
    lines.append(f"Alerte — {summary['alert'] or 'aucune'}")
    if summary["snapshot"]:
        lines.append(f"Photo — {summary['snapshot']}")
    if summary.get("snapshot_error"):
        lines.append(f"Photo impossible — {summary['snapshot_error']}")
    return " | ".join(" ".join(line.splitlines()) for line in lines)


def watch(client, args):
    start_deadline = time.monotonic() + args.start_window
    deadline = None
    baseline = None
    last = watch_reading({})
    target = None
    heated = False
    powers = []
    failures = low = 0
    code, alert = 0, None
    while True:
        try:
            # Une seconde de marge permet un dernier relevé à l’échéance.
            poll_deadline = start_deadline if deadline is None else deadline + 1
            reading = read_watch_status(client, poll_deadline)
        except (K1Error, AttributeError, KeyError, TypeError, ValueError, OverflowError) as error:
            if isinstance(error, K1Error) and error.code == 3:
                code, alert = error.code, str(error)
                break
            if isinstance(error, K1Error) and error.code == 4:
                if deadline is None:
                    code, alert = 1, "Aucune impression en cours."
                break
            failures += 1
            low = 0
            if failures == 5:
                code, alert = 2, f"Cinq échecs consécutifs de lecture Moonraker ({error})."
                break
        else:
            failures = 0
            last = reading
            if args.json:
                emit(args, reading, "")
            state = reading["state"]
            if deadline is None and state in {"printing", "paused"}:
                deadline = time.monotonic() + args.duration
                baseline = reading["filament_mm"]
            if deadline is not None:
                extruder = reading["extruder"]
                if extruder["target"] != target:
                    target = extruder["target"]
                    heated = False
                    low = 0
                temperature, power = extruder["temperature"], extruder["power"]
                if target and temperature is not None and abs(temperature - target) <= 2:
                    heated = True
                monitor_power = heated and target >= args.min_print_temp and power is not None
                if monitor_power:
                    powers.append(power)

                if state == "paused":
                    code, alert = 6, "Impression en pause."
                    break
                if state == "complete":
                    code = 5
                    break
                if state != "printing":
                    code, alert = 1, f"Impression {state_text(state) or 'sans état connu'}."
                    break
                if heated and temperature is not None and temperature < target - args.temp_drop:
                    code, alert = 6, "Chute de température de la buse."
                    break
                z = reading["z_mm"]
                if monitor_power and z is not None and z > 1 and power < args.min_power:
                    low += 1
                    if low >= args.low_readings:
                        code, alert = 6, "Débit de filament probablement arrêté (puissance de chauffe basse)."
                        break
                else:
                    low = 0

        remaining = (deadline if deadline is not None else start_deadline) - time.monotonic()
        if remaining <= 0:
            if deadline is None:
                code, alert = 1, "Aucune impression en cours."
            break
        time.sleep(min(args.interval, remaining))

    filament = last["filament_mm"]
    power = {"mean": sum(powers) / len(powers), "min": min(powers), "max": max(powers)} if powers else None
    summary = {
        **last,
        "type": "summary",
        "time": date_text(time.time()),
        "filament_mm": filament - baseline if baseline is not None and filament is not None else None,
        "extruder": {**last["extruder"], "power": power},
        "alert": alert,
        "snapshot": None,
    }
    if args.snapshot:
        try:
            summary["snapshot"] = str(save_snapshot(client, args.snapshot))
        except Exception as error:  # noqa: BLE001
            summary["snapshot_error"] = str(error) or type(error).__name__
    emit(args, summary, watch_summary_text(summary))
    return code


def nonnegative_seconds(value):
    try:
        seconds = float(value)
    except ValueError:
        seconds = -1
    if not math.isfinite(seconds) or seconds < 0:
        raise argparse.ArgumentTypeError("nombre de secondes positif ou nul attendu")
    return seconds


def positive_number(value, convert):
    try:
        number = convert(value)
    except ValueError:
        number = 0
    if number <= 0 or (isinstance(number, float) and not math.isfinite(number)):
        raise argparse.ArgumentTypeError("nombre strictement positif attendu")
    return number


class ArgumentParser(argparse.ArgumentParser):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, add_help=False, **kwargs)
        self._positionals.title = "arguments"
        self._optionals.title = "options"
        self.add_argument("-h", "--help", action="help", help="afficher cette aide")

    def format_help(self):
        return super().format_help().replace("usage: ", "Utilisation : ", 1)

    def error(self, message):
        for original, translated in (
            ("the following arguments are required:", "arguments obligatoires :"),
            ("unrecognized arguments:", "arguments inconnus :"),
            ("invalid choice:", "choix invalide :"),
            ("(choose from ", "(choix possibles : "),
            ("expected one argument", "une valeur est attendue"),
            ("ignored explicit argument", "valeur superflue"),
            ("ambiguous option:", "option ambiguë :"),
            ("could match", "peut correspondre à"),
        ):
            message = message.replace(original, translated)
        raise K1Error(f"Arguments invalides ({message}). Consultez {self.prog} --help.")


def build_parser():
    parser = ArgumentParser(prog="k1", description="Piloter une Creality K1 via Moonraker.")
    parser.add_argument("--json", action="store_true", help="produire une sortie JSON")
    commands = parser.add_subparsers(dest="command", required=True, metavar="commande")

    def command(name, handler, description):
        sub = commands.add_parser(name, help=description, description=description)
        sub.set_defaults(handler=handler)
        sub.add_argument("--json", action="store_true", default=argparse.SUPPRESS,
                         help="produire une sortie JSON")
        return sub

    command("info", info, "Afficher les versions et l’état de Klipper.")
    command("status", status, "Afficher l’état de l’impression et les températures.")
    command("files", files, "Lister les fichiers G-code, du plus récent au plus ancien.")
    upload_parser = command("upload", upload, "Envoyer un fichier G-code.")
    upload_parser.add_argument("file", type=Path, metavar="FICHIER")
    upload_parser.add_argument("--start", action="store_true", help="lancer l’impression après l’envoi")
    command("start", start, "Lancer l’impression d’un fichier présent sur la K1.").add_argument(
        "filename", metavar="NOM")
    command("pause", print_action, "Mettre l’impression en pause.")
    command("resume", print_action, "Reprendre l’impression.")
    command("cancel", print_action, "Annuler l’impression.").add_argument(
        "--yes", action="store_true", help="confirmer l’annulation")
    command("gcode", gcode, "Exécuter un script G-code.").add_argument("script", metavar="SCRIPT")
    command("snapshot", snapshot, "Enregistrer une image JPEG de la caméra.").add_argument(
        "-o", dest="output", type=Path, metavar="CHEMIN", help="chemin du JPEG à enregistrer")
    command("history", history, "Afficher les dernières impressions.").add_argument(
        "-n", type=lambda value: positive_number(value, int), default=10, metavar="N",
        help="nombre d’impressions (10 par défaut)")
    command("spool", spool, "Afficher ou sélectionner la bobine active.").add_argument(
        "id", nargs="?", type=lambda value: positive_number(value, int), metavar="ID")
    wait_parser = command("wait", wait, "Suivre l’impression jusqu’à sa fin.")
    wait_parser.add_argument("--interval", type=lambda value: positive_number(value, float),
                             default=30, metavar="S", help="intervalle en secondes (30 par défaut)")
    wait_parser.add_argument("--timeout", type=nonnegative_seconds, default=0, metavar="S",
                             help="délai maximal en secondes (0 pour une attente illimitée)")
    wait_parser.add_argument("--start-window", type=lambda value: positive_number(value, float),
                             default=120, metavar="S",
                             help="délai pour détecter une impression (120 secondes par défaut)")
    watch_parser = command("watch", watch, "Surveiller une impression pendant une durée donnée.")
    watch_parser.add_argument("--duration", type=lambda value: positive_number(value, float),
                              default=600, metavar="S", help="durée du suivi en secondes (600 par défaut)")
    watch_parser.add_argument("--interval", type=lambda value: positive_number(value, float),
                              default=60, metavar="S", help="intervalle en secondes (60 par défaut)")
    watch_parser.add_argument("--snapshot", type=Path, metavar="CHEMIN", help="enregistrer un JPEG à la fin")
    watch_parser.add_argument("--min-power", type=lambda value: positive_number(value, float),
                              default=0.3, help="seuil de puissance de chauffe (0,3 par défaut)")
    watch_parser.add_argument("--low-readings", type=lambda value: positive_number(value, int),
                              default=3, metavar="N", help="nombre de relevés bas consécutifs (3 par défaut)")
    watch_parser.add_argument("--temp-drop", type=lambda value: positive_number(value, float),
                              default=8, metavar="C", help="chute de température en °C (8 par défaut)")
    watch_parser.add_argument("--min-print-temp", type=lambda value: positive_number(value, float),
                              default=170, metavar="C", help="cible minimale pour le suivi de puissance (170 °C par défaut)")
    watch_parser.add_argument("--start-window", type=lambda value: positive_number(value, float),
                              default=120, metavar="S",
                              help="délai pour détecter une impression (120 secondes par défaut)")
    return parser


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    json_output = "--json" in argv[:argv.index("--")] if "--" in argv else "--json" in argv
    try:
        args = build_parser().parse_args(argv)
        json_output = args.json
        if args.command == "cancel" and not args.yes:
            raise K1Error("Annulation refusée. Ajoutez --yes pour confirmer.")
        with requests.Session() as session:
            return args.handler(Client(session), args) or 0
    except K1Error as error:
        code, message = error.code, str(error)
    except OSError as error:
        code, message = 1, f"Erreur de fichier ({error.filename or error})."
    except (AttributeError, KeyError, TypeError, ValueError, OverflowError) as error:
        code, message = 1, f"Réponse Moonraker invalide ({error})."
    print(json.dumps({"error": message, "code": code}, ensure_ascii=False) if json_output else message,
          file=sys.stderr)
    return code


if __name__ == "__main__":
    sys.exit(main())
