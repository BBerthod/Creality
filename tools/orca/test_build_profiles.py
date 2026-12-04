import json

import pytest
from build_profiles import flatten_profile, index_profiles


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
