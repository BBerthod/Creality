import json

import pytest
from build_profiles import PRESETS, build_profiles, flatten_profile, index_profiles


def test_build_profiles_applies_category_overrides(tmp_path):
    upstream = tmp_path / "upstream"
    output = tmp_path / "output"
    for category, presets in PRESETS.items():
        directory = upstream / "Creality" / category
        directory.mkdir(parents=True)
        for slug, name in presets.items():
            profile = {"name": name}
            if category == "machine":
                profile["layer_change_gcode"] = ";AFTER_LAYER_CHANGE\n;[layer_z]"
            if category == "process" and slug == "standard":
                profile["accel_to_decel_enable"] = "1"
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
                assert profile["accel_to_decel_enable"] == "0"
            else:
                assert "accel_to_decel_enable" not in profile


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
