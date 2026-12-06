import json

import pytest
from build_profiles import PRESETS, build_profiles, flatten_profile, index_profiles


def test_build_profiles_applies_category_overrides(tmp_path):
    upstream = tmp_path / "upstream"
    output = tmp_path / "output"
    process_defaults = {
        "accel_to_decel_enable": "1", "brim_type": "auto_brim", "brim_width": "3",
        "initial_layer_speed": "60", "initial_layer_infill_speed": "60",
    }
    process_overrides = {
        "accel_to_decel_enable": "0", "brim_type": "outer_only", "brim_width": "5",
        "initial_layer_speed": "40", "initial_layer_infill_speed": "40",
    }
    plate_keys = (
        "cool_plate_temp", "cool_plate_temp_initial_layer", "eng_plate_temp", "eng_plate_temp_initial_layer",
        "hot_plate_temp", "hot_plate_temp_initial_layer", "textured_plate_temp", "textured_plate_temp_initial_layer",
    )
    filament_defaults = {key: ["55"] for key in plate_keys}
    filament_defaults.update(nozzle_temperature=["205"], nozzle_temperature_initial_layer=["210"])
    pla_overrides = {key: ["60"] for key in plate_keys}
    pla_overrides.update(nozzle_temperature=["215"], nozzle_temperature_initial_layer=["220"])
    for category, presets in PRESETS.items():
        directory = upstream / "Creality" / category
        directory.mkdir(parents=True)
        for slug, name in presets.items():
            profile = {"name": name}
            if category == "machine":
                profile["layer_change_gcode"] = ";AFTER_LAYER_CHANGE\n;[layer_z]"
            if category == "process":
                profile.update(process_defaults)
            if category == "filament":
                profile.update(filament_defaults)
            (directory / f"{slug}.json").write_text(json.dumps(profile), encoding="utf-8")

    build_profiles(upstream, output)

    for category, presets in PRESETS.items():
        for slug in presets:
            profile = json.loads((output / category / f"{slug}.json").read_text(encoding="utf-8"))
            if category == "machine":
                assert profile["layer_change_gcode"] == (
                    ";AFTER_LAYER_CHANGE\n;[layer_z]\n"
                    "SET_PRINT_STATS_INFO TOTAL_LAYER={total_layer_count} CURRENT_LAYER={layer_num + 1}"
                )
            else:
                assert "layer_change_gcode" not in profile
            if category == "process":
                assert {key: profile[key] for key in process_overrides} == process_overrides
            else:
                assert process_overrides.keys().isdisjoint(profile)
            if category == "filament":
                expected = pla_overrides if slug == "pla" else filament_defaults
                assert {key: profile[key] for key in expected} == expected
            else:
                assert pla_overrides.keys().isdisjoint(profile)


def test_inheritance_uses_profile_names_and_prefers_creality(tmp_path):
    creality = tmp_path / "Creality"
    library = tmp_path / "Library"
    (creality / "nested").mkdir(parents=True)
    library.mkdir()
    fixtures = {
        creality / "nested/custom.json": {"name": "Child", "inherits": "Parent", "speed": "100"},
        creality / "middle.json": {"name": "Parent", "inherits": "Root", "speed": "80"},
        creality / "base.json": {"name": "Root", "speed": "50", "temperatures": ["200", "210"]},
        library / "base.json": {"name": "Root", "temperatures": ["240"]},
    }
    for path, profile in fixtures.items():
        path.write_text(json.dumps(profile), encoding="utf-8")

    values, chain = flatten_profile(index_profiles(creality, library), "Child")
    assert chain == ("Root", "Parent", "Child")
    assert values == {"name": "Child", "speed": "100", "temperatures": ["200", "210"]}


@pytest.mark.parametrize(
    ("parent", "error"),
    [("Missing", "Parent introuvable : Child → Parent → Missing"), ("Child", "Cycle d’héritage : Child → Parent → Child")],
)
def test_invalid_inheritance(tmp_path, parent, error):
    for name, inherits in [("Child", "Parent"), ("Parent", parent)]:
        path = tmp_path / f"{name}.json"
        path.write_text(json.dumps({"name": name, "inherits": inherits}), encoding="utf-8")
    with pytest.raises(ValueError, match=error):
        flatten_profile(index_profiles(tmp_path), "Child")
