import json
from pathlib import Path
from unittest.mock import Mock, call, patch

import k1
import pytest
import requests

BASE_URL = "http://192.168.1.133:7125"
READY = {"klippy_state": "ready", "moonraker_version": "v0.9.3"}
START_CHECK_PATH = "/printer/objects/query?print_stats&virtual_sdcard&idle_timeout"
WATCH_PATH = "/printer/objects/query?print_stats&virtual_sdcard&gcode_move&extruder&webhooks"


def response(result=None, *, status_code=200, error=None, content=b""):
    reply = requests.Response()
    reply.status_code = status_code
    reply._content = content or json.dumps(
        {"result": result} if error is None else {"error": error}
    ).encode()
    return reply


def print_status(state="printing", progress=0.25, *, layers=None, total_duration=None,
                 sd_active=False, idle_state="Ready"):
    stats = {"state": state, "filename": "pièce.gcode", "print_duration": 60}
    if layers is not None:
        stats["info"] = layers
    if total_duration is not None:
        stats["total_duration"] = total_duration
    return response({"status": {
        "print_stats": stats,
        "virtual_sdcard": {"progress": progress, "is_active": sd_active},
        "idle_timeout": {"state": idle_state},
        "extruder": {"temperature": 201.2, "target": 205},
        "heater_bed": {"temperature": 58, "target": 60},
    }})


@pytest.fixture
def http(monkeypatch):
    for key in ("K1_HOST", "K1_MOONRAKER_PORT", "K1_CAMERA_URL", "K1_TIMEOUT"):
        monkeypatch.delenv(key, raising=False)
    with patch("k1.requests.Session", autospec=True) as session:
        request = session.return_value.__enter__.return_value.request
        request.side_effect = AssertionError("Requête HTTP imprévue")
        yield request


@pytest.fixture
def wait_clock():
    clock = Mock(return_value=100)

    def advance(seconds):
        clock.return_value += seconds

    with patch("k1.time.monotonic", clock), patch("k1.time.sleep", side_effect=advance) as sleep:
        yield clock, sleep


def test_status_with_layers(http, capsys):
    http.side_effect = [print_status(layers={"current_layer": 2, "total_layer": 12}, total_duration=70)]
    assert k1.main(["--json", "status"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data == {
        "state": "printing", "filename": "pièce.gcode", "progress_pct": 25.0,
        "elapsed_seconds": 70, "remaining_seconds": 180.0,
        "current_layer": 2, "total_layer": 12,
        "extruder": {"temperature": 201.2, "target": 205},
        "heater_bed": {"temperature": 58, "target": 60},
    }
    http.assert_called_once_with(
        "GET", BASE_URL + "/printer/objects/query?print_stats&virtual_sdcard&display_status"
        "&extruder&heater_bed&toolhead&fan&webhooks", timeout=10,
    )


def test_status_without_layers_or_progress(http, capsys):
    http.side_effect = [print_status(progress=0)]
    assert k1.main(["status"]) == 0
    output = capsys.readouterr().out
    assert "Couche" not in output
    assert "Temps restant estimé — inconnu" in output
    assert "Buse — 201.2 °C (cible 205.0 °C)" in output


@pytest.mark.parametrize("status_code", [200, 400])
def test_api_error(http, capsys, status_code):
    http.side_effect = [response(status_code=status_code, error={"code": 400, "message": "Fichier absent"})]
    assert k1.main(["files", "--json"]) == 1
    captured = capsys.readouterr()
    assert not captured.out
    assert json.loads(captured.err) == {"error": "Moonraker — Fichier absent", "code": 1}


@pytest.mark.parametrize("failure", [requests.ConnectionError, requests.Timeout])
def test_unreachable(http, capsys, failure):
    http.side_effect = failure
    assert k1.main(["status"]) == 2
    assert "Imprimante injoignable" in capsys.readouterr().err


def test_start_requires_ready_klipper(http, capsys):
    http.side_effect = [response({"klippy_state": "startup"})]
    assert k1.main(["start", "part.gcode"]) == 3
    assert "Klipper n’est pas prêt (startup)" in capsys.readouterr().err
    http.assert_called_once_with("GET", BASE_URL + "/server/info", timeout=10)


@pytest.mark.parametrize("state", ["printing", "paused"])
def test_start_refuses_active_print(http, capsys, state):
    http.side_effect = [response(READY), print_status(state)]
    assert k1.main(["start", "part.gcode"]) == 1
    assert "Démarrage refusé" in capsys.readouterr().err
    assert http.call_count == 2


@pytest.mark.parametrize("activity", [{"sd_active": True}, {"idle_state": "Printing"}])
def test_start_refuses_other_printer_activity(http, capsys, activity):
    http.side_effect = [response(READY), print_status("standby", **activity)]
    assert k1.main(["start", "part.gcode"]) == 1
    assert "Démarrage refusé" in capsys.readouterr().err
    assert http.call_args_list == [
        call("GET", BASE_URL + "/server/info", timeout=10),
        call("GET", BASE_URL + START_CHECK_PATH, timeout=10),
    ]


def test_cancel_without_confirmation(http, capsys):
    assert k1.main(["cancel"]) == 1
    assert "--yes" in capsys.readouterr().err
    http.assert_not_called()


@pytest.fixture
def gcode_file(tmp_path):
    path = tmp_path / "pièce.gcode"
    path.write_bytes(b"G28\n")
    return path


@pytest.fixture
def upload_reply(gcode_file):
    payload = {
        "item": {"path": "pièces/pièce.gcode", "root": "gcodes", "size": 4},
        "print_started": False,
        "print_queued": False,
        "action": "create_file",
    }

    def reply(*args, **kwargs):
        assert args == ("POST", BASE_URL + "/server/files/upload")
        files = kwargs.pop("files")
        assert kwargs == {"timeout": 10, "data": {"root": "gcodes"}}
        name, stream, content_type = files["file"]
        assert name == gcode_file.name and stream.read() == b"G28\n"
        assert content_type == "application/octet-stream"
        return response(content=json.dumps(payload).encode(), status_code=201)

    return payload, reply


def test_upload_without_start(http, gcode_file, upload_reply, capsys):
    payload, reply = upload_reply
    http.side_effect = reply
    assert k1.main(["upload", str(gcode_file), "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == payload
    assert http.call_count == 1


def test_upload_then_checks_and_starts(http, gcode_file, upload_reply, capsys):
    payload, reply = upload_reply
    replies = iter([reply, response(READY), print_status("standby"), response("ok")])

    def respond(*args, **kwargs):
        reply = next(replies)
        return reply(*args, **kwargs) if callable(reply) else reply

    http.side_effect = respond
    assert k1.main(["upload", str(gcode_file), "--start", "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == {**payload, "print_started": True}
    assert http.call_args_list[1:] == [
        call("GET", BASE_URL + "/server/info", timeout=10),
        call("GET", BASE_URL + START_CHECK_PATH, timeout=10),
        call("POST", BASE_URL + "/printer/print/start", timeout=10,
             json={"filename": payload["item"]["path"]}),
    ]


def test_upload_reports_refused_start_after_sending(http, gcode_file, upload_reply, capsys):
    payload, _ = upload_reply
    http.side_effect = [
        response(content=json.dumps(payload).encode(), status_code=201),
        response(READY), print_status("printing"),
    ]
    assert k1.main(["upload", str(gcode_file), "--start"]) == 1
    error = capsys.readouterr().err
    assert f"Fichier envoyé — {gcode_file.name}" in error
    assert "impression n’a pas été lancée" in error
    assert [(method, url) for (method, url), _ in http.call_args_list] == [
        ("POST", BASE_URL + "/server/files/upload"),
        ("GET", BASE_URL + "/server/info"),
        ("GET", BASE_URL + START_CHECK_PATH),
    ]


@pytest.mark.parametrize(("failure", "code", "detail"), [
    (response(status_code=500, error={"message": "Démarrage impossible"}), 1, "Démarrage impossible"),
    (requests.ConnectionError(), 2, "Imprimante injoignable"),
])
def test_upload_reports_failed_start_after_sending(http, gcode_file, upload_reply, capsys,
                                                  failure, code, detail):
    payload, _ = upload_reply
    http.side_effect = [
        response(content=json.dumps(payload).encode(), status_code=201),
        response(READY), print_status("standby"), failure,
    ]
    assert k1.main(["upload", str(gcode_file), "--start"]) == code
    error = capsys.readouterr().err
    assert f"Fichier envoyé — {gcode_file.name}" in error
    assert "impression n’a pas été lancée" in error
    assert detail in error
    assert http.call_args == call("POST", BASE_URL + "/printer/print/start", timeout=10,
                                  json={"filename": payload["item"]["path"]})


def test_snapshot_requires_jpeg(http, tmp_path, capsys):
    http.side_effect = [response(content=b"<html>Camera</html>")]
    path = tmp_path / "image.jpg"
    assert k1.main(["snapshot", "-o", str(path)]) == 1
    assert "JPEG" in capsys.readouterr().err
    assert not path.exists()


def test_snapshot_saves_jpeg(http, monkeypatch, tmp_path, capsys):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("K1_HOST", "k1.local")
    jpeg = b"\xff\xd8example"
    http.side_effect = [response(content=jpeg)]
    assert k1.main(["snapshot", "--json"]) == 0
    path = Path(json.loads(capsys.readouterr().out)["path"])
    assert path.is_absolute()
    assert path.resolve() == next(tmp_path.glob("snapshot-*.jpg")).resolve()
    assert path.read_bytes() == jpeg
    http.assert_called_once_with("GET", "http://k1.local:8080/?action=snapshot", timeout=10)


@pytest.mark.parametrize(("state", "code"), [("complete", 0), ("cancelled", 1), ("error", 1)])
def test_wait_reports_state_and_progress(http, capsys, state, code):
    http.side_effect = [print_status(progress=0.01), print_status(progress=0.09),
                        print_status(progress=0.10), print_status(state, 0.11)]
    with patch("k1.time.sleep") as sleep:
        assert k1.main(["wait", "--interval", "5", "--json"]) == code
    assert sleep.call_args_list == [call(5)] * 3
    captured = capsys.readouterr()
    assert [json.loads(line) for line in captured.out.splitlines()] == [
        {"state": "printing", "progress_pct": 1.0},
        {"state": "printing", "progress_pct": 10.0},
        {"state": state, "progress_pct": 11.0},
    ]
    if code:
        assert json.loads(captured.err)["code"] == code


def test_wait_ignores_residual_complete(http, capsys):
    http.side_effect = [print_status("complete", 1), print_status(), print_status("complete", 1)]
    with patch("k1.time.sleep"):
        assert k1.main(["wait", "--json"]) == 0
    states = [json.loads(line)["state"] for line in capsys.readouterr().out.splitlines()]
    assert states == ["printing", "complete"]
    assert http.call_count == 3


def test_wait_rejects_zero_start_window(http, capsys):
    assert k1.main(["wait", "--start-window", "0"]) == 1
    error = capsys.readouterr().err
    assert "--start-window" in error
    assert "nombre strictement positif attendu" in error
    http.assert_not_called()


@pytest.mark.parametrize("state", ["printing", "paused"])
def test_wait_accepts_active_print_received_after_start_window(http, capsys, wait_clock, state):
    clock, sleep = wait_clock
    replies = iter([print_status(state), print_status("complete", 1)])

    def respond(*args, **kwargs):
        if http.call_count == 1:
            clock.return_value = 104
        return next(replies)

    http.side_effect = respond
    assert k1.main(["wait", "--interval", "2", "--start-window", "3", "--json"]) == 0
    states = [json.loads(line)["state"] for line in capsys.readouterr().out.splitlines()]
    assert states == [state, "complete"]
    sleep.assert_called_once_with(2)
    assert http.call_count == 2


@pytest.mark.parametrize("state", ["standby", "complete"])
def test_wait_expires_without_an_active_print(http, capsys, wait_clock, state):
    http.side_effect = [print_status(state)]
    _, sleep = wait_clock
    assert k1.main(["wait", "--start-window", "3", "--timeout", "60"]) == 1
    sleep.assert_called_once_with(3)
    assert http.call_args.kwargs["timeout"] == 3
    assert "Aucune impression en cours" in capsys.readouterr().err


def test_wait_reports_reset_after_active_print(http, capsys):
    http.side_effect = [print_status("paused"), print_status("standby")]
    with patch("k1.time.sleep") as sleep:
        assert k1.main(["wait"]) == 1
    sleep.assert_called_once_with(30)
    assert "impression réinitialisée" in capsys.readouterr().err


def test_wait_stops_on_klipper_shutdown(http, capsys, wait_clock):
    clock, sleep = wait_clock
    replies = iter([
        print_status(), response(status_code=503, error={"message": "Klippy unavailable"}),
        response({"klippy_state": "shutdown"}),
    ])

    def respond(*args, **kwargs):
        if http.call_count == 3:
            clock.return_value = 103
        return next(replies)

    http.side_effect = respond
    assert k1.main(["wait", "--interval", "2", "--timeout", "3"]) == 3
    sleep.assert_called_once_with(2)
    assert http.call_count == 3
    assert "Klipper n’est pas prêt (shutdown)" in capsys.readouterr().err


def test_wait_accepts_completion_at_deadline(http, capsys, wait_clock):
    clock, sleep = wait_clock
    replies = iter([print_status(), print_status("complete", 1)])

    def respond(*args, **kwargs):
        reply = next(replies)
        if http.call_count == 2:
            clock.return_value = 103
        return reply

    http.side_effect = respond
    assert k1.main(["wait", "--interval", "2", "--timeout", "3"]) == 0
    sleep.assert_called_once_with(2)
    assert http.call_args.kwargs["timeout"] == 1
    assert "terminée" in capsys.readouterr().out


def test_wait_fails_after_five_consecutive_disconnects(http, capsys):
    http.side_effect = [requests.ConnectionError()] * 5
    with patch("k1.time.sleep") as sleep:
        assert k1.main(["wait"]) == 2
    assert http.call_count == 5
    assert sleep.call_args_list == [call(30)] * 4
    assert "Cinq échecs consécutifs" in capsys.readouterr().err


def test_wait_recovers_and_resets_failure_count(http):
    failures = [requests.Timeout()] * 4
    http.side_effect = [*failures, print_status(), *failures, print_status("complete", 1)]
    with patch("k1.time.sleep"):
        assert k1.main(["wait"]) == 0
    assert http.call_count == 10


def test_wait_caps_sleep_and_request_timeout_at_deadline(http, capsys, wait_clock):
    http.side_effect = [print_status()]
    _, sleep = wait_clock
    assert k1.main(["wait", "--timeout", "3"]) == 4
    sleep.assert_called_once_with(3)
    assert http.call_args.kwargs["timeout"] == 3
    assert "Délai d’attente dépassé" in capsys.readouterr().err


def watch_status(state="printing", *, progress=0.25, z=2, filament=10, temperature=215,
                 target=215, power=0.5, layers=None, klipper="ready"):
    return response({"status": {
        "print_stats": {"state": state, "filament_used": filament, "info": layers},
        "virtual_sdcard": {"progress": progress},
        "gcode_move": {"gcode_position": [0, 0, z, 0]},
        "extruder": {"temperature": temperature, "target": target, "power": power},
        "webhooks": {"state": klipper},
    }})


def test_watch_reports_readings_and_window_summary(http, capsys, wait_clock):
    http.side_effect = [watch_status(power=0.4), watch_status(power=0.6, filament=13),
                        watch_status(progress=0.5, z=3, filament=18, power=0.5,
                                     layers={"current_layer": 5, "total_layer": 10})]
    _, sleep = wait_clock
    assert k1.main(["watch", "--duration", "3", "--interval", "2", "--json"]) == 0
    first, second, third, summary = map(json.loads, capsys.readouterr().out.splitlines())
    assert [reading["type"] for reading in (first, second, third)] == ["reading"] * 3
    assert [reading["filament_mm"] for reading in (first, second, third)] == [10, 13, 18]
    assert summary.pop("time")
    assert summary == {
        "type": "summary", "state": "printing", "progress_pct": 50.0, "z_mm": 3,
        "current_layer": 5, "total_layer": 10, "filament_mm": 8,
        "extruder": {"temperature": 215, "target": 215, "power": {"mean": 0.5, "min": 0.4, "max": 0.6}},
        "alert": None, "snapshot": None,
    }
    assert sleep.call_args_list == [call(2), call(1)]
    assert http.call_args_list == [call("GET", BASE_URL + WATCH_PATH, timeout=timeout)
                                  for timeout in (10, 2, 1)]


def test_watch_ignores_initial_heating(http, capsys, wait_clock):
    http.side_effect = [watch_status(temperature=temp, power=0.1) for temp in (100, 150, 200)]
    assert k1.main(["--json", "watch", "--duration", "2", "--interval", "1"]) == 0
    summary = json.loads(capsys.readouterr().out.splitlines()[-1])
    assert summary["alert"] is None
    assert summary["extruder"]["power"] is None


def test_watch_ignores_low_power_during_bed_probing(http, capsys, wait_clock):
    http.side_effect = [watch_status(temperature=130, target=130, z=3, power=0.1)] * 4
    assert k1.main(["watch", "--duration", "3", "--interval", "1", "--json"]) == 0
    *readings, summary = map(json.loads, capsys.readouterr().out.splitlines())
    assert len(readings) == 4
    assert summary["alert"] is None
    assert summary["extruder"]["power"] is None


def test_watch_ignores_cooldown_until_reaching_lower_target(http, capsys, wait_clock):
    cooldown = [watch_status(temperature=220, target=220)]
    cooldown.extend(watch_status(temperature=temp, target=215, power=0) for temp in (220, 219, 218))
    http.side_effect = cooldown
    assert k1.main(["watch", "--duration", "3", "--interval", "1", "--json"]) == 0
    summary = json.loads(capsys.readouterr().out.splitlines()[-1])
    assert summary["alert"] is None
    assert summary["extruder"]["power"] == {"mean": 0.5, "min": 0.5, "max": 0.5}

    http.reset_mock()
    at_target = [watch_status(temperature=215, target=215, power=0)] * 3
    http.side_effect = [*cooldown, *at_target]
    assert k1.main(["watch", "--interval", "1", "--json"]) == 6
    summary = json.loads(capsys.readouterr().out.splitlines()[-1])
    assert "puissance de chauffe basse" in summary["alert"]
    assert summary["extruder"]["power"] == {"mean": 0.125, "min": 0, "max": 0.5}
    assert http.call_count == 7


def test_watch_reports_temperature_drop_after_reaching_new_target(http, capsys, wait_clock):
    http.side_effect = [watch_status(temperature=213), watch_status(temperature=213, target=230),
                        watch_status(temperature=228, target=230), watch_status(temperature=221, target=230)]
    assert k1.main(["watch", "--interval", "1"]) == 6
    line, = capsys.readouterr().out.splitlines()
    assert "Chute de température de la buse" in line
    assert "221.0 °C (cible 230.0 °C)" in line
    assert http.call_count == 4


def test_watch_reports_three_consecutive_low_power_readings(http, capsys, wait_clock):
    http.side_effect = [watch_status(power=power) for power in (0.1, 0.1, 0.3, 0.1, 0.1, 0.1)]
    assert k1.main(["watch", "--interval", "1"]) == 6
    assert "Débit de filament probablement arrêté" in capsys.readouterr().out
    assert http.call_count == 6


@pytest.mark.parametrize("heights", [(0.2, 1, 0.8), (1, 1, 1)], ids=["below", "at-boundary"])
def test_watch_ignores_low_power_at_or_below_one_mm(http, capsys, wait_clock, heights):
    http.side_effect = [watch_status(power=0.1, z=z) for z in heights]
    assert k1.main(["watch", "--duration", "2", "--interval", "1"]) == 0
    assert "Alerte — aucune" in capsys.readouterr().out


@pytest.mark.parametrize(("state", "code", "text"), [
    ("paused", 6, "Alerte — Impression en pause"), ("complete", 5, "Alerte — aucune"),
    ("cancelled", 1, "Alerte — Impression annulée"), ("error", 1, "Alerte — Impression en erreur"),
])
def test_watch_reports_print_state(http, capsys, wait_clock, state, code, text):
    http.side_effect = [watch_status(), watch_status(state, temperature=150)]
    assert k1.main(["watch", "--interval", "1"]) == code
    assert text in capsys.readouterr().out
    assert http.call_count == 2


def test_watch_detects_paused_print_immediately(http, capsys, wait_clock):
    http.side_effect = [watch_status("paused")]
    assert k1.main(["watch"]) == 6
    assert "Impression en pause" in capsys.readouterr().out
    http.assert_called_once()


def test_watch_reports_klipper_shutdown_before_print_state(http, capsys, wait_clock):
    http.side_effect = [watch_status("paused", klipper="shutdown")]
    assert k1.main(["watch"]) == 3
    assert "Klipper n’est pas prêt (shutdown)" in capsys.readouterr().out
    http.assert_called_once_with("GET", BASE_URL + WATCH_PATH, timeout=10)


def test_watch_stops_on_klipper_shutdown_after_objects_http_503(http, capsys, wait_clock):
    def respond(method, url, *, timeout):
        if url == BASE_URL + "/server/info":
            return response({"klippy_state": "shutdown"})
        return response(status_code=503)

    http.side_effect = respond
    _, sleep = wait_clock
    assert k1.main(["watch", "--json"]) == 3
    summary = json.loads(capsys.readouterr().out)
    assert summary["type"] == "summary"
    assert "Klipper n’est pas prêt (shutdown)" in summary["alert"]
    assert http.call_args_list == [call("GET", BASE_URL + path, timeout=10)
                                  for path in (WATCH_PATH, "/server/info")]
    sleep.assert_not_called()


def test_watch_expires_without_an_active_print(http, capsys, wait_clock):
    http.side_effect = [watch_status("complete"), watch_status("standby")]
    _, sleep = wait_clock
    assert k1.main(["watch", "--interval", "2", "--start-window", "3"]) == 1
    assert "Aucune impression en cours" in capsys.readouterr().out
    assert sleep.call_args_list == [call(2), call(1)]
    assert http.call_count == 2


def test_watch_fails_after_five_consecutive_disconnects(http, capsys, wait_clock):
    http.side_effect = [requests.ConnectionError()] * 5
    _, sleep = wait_clock
    assert k1.main(["watch", "--interval", "1"]) == 2
    assert "Cinq échecs consécutifs" in capsys.readouterr().out
    assert http.call_count == 5
    assert sleep.call_args_list == [call(1)] * 4


@pytest.mark.parametrize("missing", ["extruder", "temperature", "target"])
def test_watch_fails_after_five_incomplete_extruder_readings(http, capsys, wait_clock, missing):
    result = watch_status().json()["result"]
    objects = result["status"]
    if missing == "extruder":
        del objects["extruder"]
    else:
        del objects["extruder"][missing]
    incomplete = [response(result)] * 5
    http.side_effect = [watch_status(), *incomplete, watch_status("complete")]
    assert k1.main(["watch", "--interval", "1", "--json"]) == 2
    reading, summary = map(json.loads, capsys.readouterr().out.splitlines())
    assert reading["type"] == "reading"
    assert "Cinq échecs consécutifs" in summary["alert"]
    assert http.call_count == 6


def test_watch_successful_reading_resets_failure_count(http, capsys, wait_clock):
    failures = [requests.Timeout(), response(status_code=503), response(READY),
                response({}), response({"status": []})]
    http.side_effect = [*failures, watch_status(), *failures, watch_status("complete")]
    assert k1.main(["watch", "--interval", "1"]) == 5
    assert "terminée" in capsys.readouterr().out


@pytest.mark.parametrize(("state", "code"), [("printing", 0), ("paused", 6), ("complete", 5)])
def test_watch_saves_snapshot_at_end(http, tmp_path, capsys, wait_clock, state, code):
    jpeg = b"\xff\xd8example"
    http.side_effect = [watch_status(), watch_status(state), response(content=jpeg)]
    path = tmp_path / "suivi.jpg"
    assert k1.main(["watch", "--duration", "1", "--snapshot", str(path), "--json"]) == code
    first, last, summary = map(json.loads, capsys.readouterr().out.splitlines())
    assert (first["state"], last["state"]) == ("printing", state)
    assert summary["snapshot"] == str(path)
    assert path.read_bytes() == jpeg
    assert http.call_args == call("GET", "http://192.168.1.133:8080/?action=snapshot", timeout=10)


def test_watch_reports_snapshot_failure_in_summary(http, tmp_path, capsys, wait_clock):
    http.side_effect = [watch_status("paused"), response(content=b"invalide")]
    path = tmp_path / "suivi.jpg"
    assert k1.main(["watch", "--snapshot", str(path), "--json"]) == 6
    _, summary = map(json.loads, capsys.readouterr().out.splitlines())
    assert summary["alert"] == "Impression en pause."
    assert summary["snapshot"] is None
    assert "JPEG" in summary["snapshot_error"]
    assert not path.exists()


def test_watch_preserves_summary_when_snapshot_user_is_unknown(http, capsys, wait_clock):
    http.side_effect = [watch_status(), watch_status("complete", filament=18),
                        response(content=b"\xff\xd8example")]
    assert k1.main(["watch", "--interval", "1", "--snapshot", "~utilisateur_inexistant/x.jpg", "--json"]) == 5
    _, _, summary = map(json.loads, capsys.readouterr().out.splitlines())
    assert summary["type"] == "summary"
    assert summary["state"] == "complete"
    assert summary["filament_mm"] == 8
    assert summary["alert"] is None
    assert summary["snapshot"] is None
    assert "home directory" in summary["snapshot_error"]


def test_status_reports_klipper_shutdown(http, capsys):
    http.side_effect = [response(status_code=503, error={"code": 503, "message": "Klippy unavailable"}),
                        response({"klippy_state": "shutdown"})]
    assert k1.main(["status"]) == 3
    assert "Klipper n’est pas prêt (shutdown)" in capsys.readouterr().err


@pytest.mark.parametrize("command", ["status", "wait"])
def test_reports_klipper_shutdown_from_webhooks(http, capsys, wait_clock, command):
    _, sleep = wait_clock
    http.side_effect = [response({"status": {
        "webhooks": {"state": "shutdown", "state_message": "Heater fault"},
    }})]
    assert k1.main([command]) == 3
    error = capsys.readouterr().err
    assert "Klipper n’est pas prêt (shutdown)" in error
    assert "Heater fault" in error
    http.assert_called_once()
    sleep.assert_not_called()


def test_info_uses_configured_host_port_and_timeout(http, monkeypatch, capsys):
    monkeypatch.setenv("K1_HOST", "k1.local")
    monkeypatch.setenv("K1_MOONRAKER_PORT", "8125")
    monkeypatch.setenv("K1_TIMEOUT", "2.5")
    http.side_effect = [response(READY), response({"software_version": "v0.12.0"})]
    assert k1.main(["info", "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == {**READY, "klipper_version": "v0.12.0"}
    assert http.call_args_list == [
        call("GET", "http://k1.local:8125/server/info", timeout=2.5),
        call("GET", "http://k1.local:8125/printer/info", timeout=2.5),
    ]


def test_info_succeeds_when_klipper_is_shutdown(http, capsys):
    server = {**READY, "klippy_state": "shutdown"}
    http.side_effect = [response(server)]
    assert k1.main(["info", "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == {**server, "klipper_version": None}
    http.assert_called_once_with("GET", BASE_URL + "/server/info", timeout=10)


@pytest.mark.parametrize(("argv", "path", "body"), [
    (["start", "A+B/é #.gcode"], "/printer/print/start", {"filename": "A+B/é #.gcode"}),
    (["gcode", "G28\nM117 Café & gâteau"], "/printer/gcode/script", {"script": "G28\nM117 Café & gâteau"}),
    (["pause"], "/printer/print/pause", {}),
    (["resume"], "/printer/print/resume", {}),
    (["cancel", "--yes"], "/printer/print/cancel", {}),
])
def test_printer_commands(http, argv, path, body):
    replies = [response(READY)]
    if argv[0] == "start":
        replies.append(print_status("standby"))
    http.side_effect = [*replies, response("ok")]
    assert k1.main(argv) == 0
    expected = {"json": body} if body else {}
    assert http.call_args == call("POST", BASE_URL + path, timeout=10, **expected)


def test_files_are_sorted_by_modification_date(http, capsys):
    http.side_effect = [response([
        {"path": "old.gcode", "size": 1, "modified": 100},
        {"path": "nested/recent.gcode", "size": 25, "modified": 101},
    ])]
    assert k1.main(["files", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert [entry["name"] for entry in data] == ["nested/recent.gcode", "old.gcode"]
    assert data[0]["size_bytes"] == 25
    http.assert_called_once_with("GET", BASE_URL + "/server/files/list", timeout=10, params={"root": "gcodes"})


def test_history(http, capsys):
    http.side_effect = [response({"jobs": [{"filename": "part.gcode", "status": "completed",
                                           "total_duration": 85, "filament_used": 12.5, "end_time": 100}]})]
    assert k1.main(["history", "-n", "3", "--json"]) == 0
    job, = json.loads(capsys.readouterr().out)
    assert (job["filename"], job["state"], job["duration_seconds"], job["filament_mm"]) == (
        "part.gcode", "completed", 85, 12.5,
    )
    assert job["date"]
    http.assert_called_once_with("GET", BASE_URL + "/server/history/list", timeout=10,
                                 params={"limit": 3, "order": "desc"})


def test_spool_get_and_set(http, capsys):
    http.side_effect = [response({"spool_id": None}), response({"spool_id": 12})]
    assert k1.main(["spool", "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == {"spool_id": None}
    assert k1.main(["spool", "12", "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == {"spool_id": 12}
    url = BASE_URL + "/server/spoolman/spool_id"
    assert http.call_args_list == [call("GET", url, timeout=10),
                                   call("POST", url, timeout=10, json={"spool_id": 12})]
