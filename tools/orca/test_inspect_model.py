import numpy as np
import pytest
import trimesh
from inspect_model import inspect_model


def test_cube(tmp_path):
    path = tmp_path / "cube.stl"
    trimesh.creation.box(extents=[20, 20, 20]).export(path)
    result = inspect_model(path)
    assert result["dimensions_mm"] == pytest.approx([20, 20, 20])
    assert result["volume_cm3"] == pytest.approx(8)
    assert result["pla_grams"] == pytest.approx(9.92)
    assert result["petg_grams"] == pytest.approx(10.16)
    assert result["watertight"]
    assert result["body_count"] == 1
    assert len(result["orientations"]) == 7
    for candidate in result["orientations"]:
        assert candidate["height_mm"] == pytest.approx(20)
        assert candidate["contact_mm2"] == pytest.approx(400)
        assert candidate["overhang_mm2"] == pytest.approx(0)
        assert candidate["fits"]


def test_inverted_cube_contact_and_overhang(tmp_path):
    path = tmp_path / "inverted-cube.stl"
    mesh = trimesh.creation.box(extents=[20, 20, 20])
    mesh.invert()
    mesh.export(path)

    for candidate in inspect_model(path)["orientations"]:
        assert candidate["contact_mm2"] == pytest.approx(400)
        assert candidate["overhang_mm2"] == pytest.approx(0)


def test_repairs_winding_and_inversion_across_bodies(tmp_path):
    path = tmp_path / "two-cubes.stl"
    first = trimesh.creation.box(extents=[20, 20, 20])
    first.invert()
    second = trimesh.creation.box(extents=[20, 20, 20])
    second.faces[0] = second.faces[0, ::-1]
    second.apply_translation([30, 0, 0])
    trimesh.util.concatenate([first, second]).export(path)

    result = inspect_model(path)
    assert result["volume_cm3"] == pytest.approx(16)
    assert result["body_count"] == 2
    floor = next(candidate for candidate in result["orientations"] if candidate["orientation"] == "-Z")
    assert floor["contact_mm2"] == pytest.approx(800)
    assert floor["overhang_mm2"] == pytest.approx(0)


def test_two_10mm_cubes_with_one_inverted(tmp_path):
    path = tmp_path / "two-10mm-cubes.stl"
    first = trimesh.creation.box(extents=[10, 10, 10])
    second = first.copy()
    second.invert()
    second.apply_translation([20, 0, 0])
    trimesh.util.concatenate([first, second]).export(path)

    result = inspect_model(path)
    assert result["volume_cm3"] == pytest.approx(2)
    assert result["body_count"] == 2
    floor = next(candidate for candidate in result["orientations"] if candidate["orientation"] == "-Z")
    assert floor["contact_mm2"] == pytest.approx(200)
    assert floor["overhang_mm2"] == pytest.approx(0)


def test_orientations_that_fit_rank_first(tmp_path):
    path = tmp_path / "box.stl"
    trimesh.creation.box(extents=[230, 100, 10]).export(path)

    orientations = inspect_model(path)["orientations"]
    fits = [candidate["fits"] for candidate in orientations]
    assert any(fits) and not all(fits)
    assert fits == sorted(fits, reverse=True)


def test_t_overhang_and_largest_hull_face(tmp_path):
    foot = trimesh.creation.box(extents=[10, 4, 20])
    top_left = trimesh.creation.box(extents=[10, 4, 4])
    top_right = top_left.copy()
    top_left.apply_translation([-10, 0, 12])
    top_right.apply_translation([10, 0, 12])
    # Deux ailes et le centre du sommet forment l’extérieur d'un T continu.
    crown = trimesh.creation.box(extents=[10, 4, 4])
    crown.apply_translation([0, 0, 12])
    pieces = [foot, top_left, top_right, crown]
    faces = []
    for piece in pieces:
        internal = np.zeros(len(piece.faces), dtype=bool)
        if piece is foot:
            internal = piece.face_normals[:, 2] > 0.9
        elif piece is crown:
            internal = (piece.face_normals[:, 2] < -0.9) | (np.abs(piece.face_normals[:, 0]) > 0.9)
        elif piece is top_left:
            internal = piece.face_normals[:, 0] > 0.9
        elif piece is top_right:
            internal = piece.face_normals[:, 0] < -0.9
        piece.update_faces(~internal)
        faces.append(piece)
    path = tmp_path / "t.stl"
    trimesh.util.concatenate(faces).export(path)

    result = inspect_model(path)
    assert result["watertight"]
    assert result["body_count"] == 1
    candidates = {item["orientation"]: item for item in result["orientations"]}
    assert candidates["-Z"]["height_mm"] == pytest.approx(24)
    assert candidates["-Z"]["contact_mm2"] == pytest.approx(40)
    assert candidates["-Z"]["overhang_mm2"] == pytest.approx(80)
    assert candidates["+Z"]["contact_mm2"] == pytest.approx(120)
    assert candidates["+Z"]["overhang_mm2"] == pytest.approx(0)
    largest = candidates["largest-face"]
    assert largest["height_mm"] == pytest.approx(4)
    assert largest["contact_mm2"] == pytest.approx(320)
    assert result["orientations"][0]["contact_mm2"] == pytest.approx(320)
