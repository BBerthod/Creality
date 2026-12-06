import json
import subprocess

import pytest
import slice as slicer


@pytest.fixture
def inputs(tmp_path, monkeypatch):
    profiles = tmp_path / "profiles"
    fixtures = {
        "machine/k1-0.4.json": {"type": "machine"},
        "process/standard.json": {
            "type": "process", "layer_height": "0.2", "sparse_infill_density": "15%", "count": 3,
        },
        "filament/pla.json": {"type": "filament", "nozzle_temperature": ["215"]},
    }
    for name, profile in fixtures.items():
        path = profiles / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(profile), encoding="utf-8")
    monkeypatch.setattr(slicer, "PROFILES", profiles)
    monkeypatch.setattr(slicer, "DATADIR", tmp_path / "datadir")
    monkeypatch.setenv("ORCA_BIN", "/test/OrcaSlicer")
    models = [tmp_path / "model one.stl", tmp_path / "model two.stl"]
    for path in models:
        path.touch()
    return models, profiles


@pytest.mark.parametrize("orientation", ["keep", "auto", "largest-face"])
def test_slice_invokes_orca_with_overrides_and_reads_results(tmp_path, inputs, monkeypatch, capsys, orientation):
    models, profiles = inputs
    outdir = tmp_path / "output"

    def run(command, **kwargs):
        assert kwargs["check"] is False
        assert command[0] == "/test/OrcaSlicer"
        assert command[-2:] == list(map(str, models))
        flags = {
            "--datadir": str(tmp_path / "datadir"),
            "--load-settings": f"{profiles}/machine/k1-0.4.json;{outdir}/process.override.json",
            "--load-filaments": str(outdir / "filament.override.json"),
            "--arrange": "1",
            "--slice": "0",
            "--orient": "1" if orientation == "auto" else "0",
            "--clone-objects": "2,2",
            "--outputdir": str(outdir),
        }
        for flag, value in flags.items():
            assert command[command.index(flag) + 1] == value
        assert "--export-statistics" in command
        assert ("--ground-largest-face" in command) == (orientation == "largest-face")
        assert ("--allow-rotations=false" in command) == (orientation != "auto")

        process = json.loads((outdir / "process.override.json").read_bytes())
        assert process["layer_height"] == "0.16"
        assert process["sparse_infill_density"] == "30%"
        assert process["count"] == 2
        filament = json.loads((outdir / "filament.override.json").read_bytes())
        assert filament["nozzle_temperature"] == ["225"]
        (outdir / "plate_1.gcode").write_text("G28\n; EXECUTABLE_BLOCK_END\n", encoding="utf-8")
        (outdir / "plate_1.statistics.json").write_text(json.dumps({"summary": {
            "time": 101.2, "weight": 4.12, "filaments": [{"length": 1300}], "layer_count": 84,
        }}), encoding="utf-8")
        return subprocess.CompletedProcess(command, 0, stdout="")

    monkeypatch.setattr(slicer.subprocess, "run", run)
    assert slicer.main([
        *map(str, models), "--process", str(profiles / "process/standard.json"), "--filament", "pla",
        "--orient", orientation, "--copies", "2", "--outdir", str(outdir), "--json",
        "--set", "layer_height=0.16", "sparse_infill_density=30%", "count=2",
        "--fset", "nozzle_temperature=225",
    ]) == 0
    assert json.loads(capsys.readouterr().out) == [{
        "gcode": str(outdir / "plate_1.gcode"),
        "duration_seconds": 101,
        "filament_grams": 4.12,
        "filament_meters": 1.3,
        "layers": 84,
    }]


def test_unknown_override_is_an_argument_error(inputs, monkeypatch, capsys):
    models, _ = inputs

    def unexpected_run(*args, **kwargs):
        pytest.fail("OrcaSlicer ne doit pas être lancé avec une clé inconnue.")

    monkeypatch.setattr(slicer.subprocess, "run", unexpected_run)
    with pytest.raises(SystemExit) as exc:
        slicer.main([str(models[0]), "--process", "standard", "--filament", "pla", "--set", "inconnue=1"])
    assert exc.value.code == 2
    assert "clé inconnue" in capsys.readouterr().err


@pytest.mark.parametrize(("flag", "override"), [
    ("--set", "layer_height=abc"),
    ("--set", "sparse_infill_density=trente%"),
    ("--set", "sparse_infill_density=30"),
    ("--fset", "nozzle_temperature=chaud"),
])
def test_invalid_numeric_override_is_an_argument_error(inputs, monkeypatch, capsys, flag, override):
    models, _ = inputs

    def unexpected_run(*args, **kwargs):
        pytest.fail("OrcaSlicer ne doit pas être lancé avec une valeur invalide.")

    monkeypatch.setattr(slicer.subprocess, "run", unexpected_run)
    with pytest.raises(SystemExit) as exc:
        slicer.main([str(models[0]), "--process", "standard", "--filament", "pla", flag, override])
    assert exc.value.code == 2
    assert f"Valeur invalide pour {override.partition('=')[0]}" in capsys.readouterr().err


@pytest.mark.parametrize("content", ["", "G28\n"], ids=["empty", "truncated"])
def test_invalid_gcode_is_a_slice_error(tmp_path, inputs, monkeypatch, capsys, content):
    models, _ = inputs
    gcode = tmp_path / "output" / "plate_1.gcode"

    def run(command, **kwargs):
        gcode.write_text(content, encoding="utf-8")
        return subprocess.CompletedProcess(command, 0, stdout="")

    monkeypatch.setattr(slicer.subprocess, "run", run)
    assert slicer.main([
        str(models[0]), "--process", "standard", "--filament", "pla", "--outdir", str(gcode.parent),
    ]) == 1
    captured = capsys.readouterr()
    assert f"G-code vide ou tronqué ({gcode})" in captured.err
    assert captured.out == ""


def test_copies_of_3mf_projects_repeat_inputs(tmp_path, inputs):
    models, _ = inputs
    models[0] = models[0].with_suffix(".3mf")
    command = slicer.build_command(models, "standard.json", "pla.json", "keep", 2, tmp_path)
    assert "--clone-objects" not in command
    assert command[-4:] == list(map(str, models * 2))


def test_missing_statistics_falls_back_to_gcode(tmp_path):
    gcode = tmp_path / "plate_1.gcode"
    gcode.write_text(
        "; filament used [mm] = 1000,200\n"
        "; total filament used [g] = 3.62\n"
        "; total layers count = 100\n"
        "; estimated printing time (normal mode) = 1h 2m 3s\n",
        encoding="utf-8",
    )
    assert slicer.read_statistics(gcode) == {
        "duration_seconds": 3723,
        "filament_grams": 3.62,
        "filament_meters": 1.2,
        "layers": 100,
    }


def test_orca_failure_prints_last_30_lines(tmp_path, inputs, monkeypatch, capsys):
    models, _ = inputs
    log = "\n".join(f"Ligne {number:02}" for number in range(40))
    monkeypatch.setattr(
        slicer.subprocess, "run",
        lambda command, **kwargs: subprocess.CompletedProcess(command, 7, stdout=log),
    )
    assert slicer.main([
        str(models[0]), "--process", "standard", "--filament", "pla", "--outdir", str(tmp_path / "output"),
    ]) == 1
    assert capsys.readouterr().err.splitlines()[1:] == log.splitlines()[-30:]
