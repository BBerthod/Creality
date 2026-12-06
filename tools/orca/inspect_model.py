"""Compare des orientations d’un maillage pour le plateau de la Creality K1."""

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

import numpy as np
import trimesh

BUILD_VOLUME = np.array([220, 220, 250])
AXIS_NORMALS = dict(zip(("+X", "+Y", "+Z", "-X", "-Y", "-Z"), np.vstack((np.eye(3), -np.eye(3)))))
CONTACT_TOLERANCE = 0.1
MIN_OVERHANG_DOT = np.sqrt(0.5)


def body_count(mesh):
    # Count edge-connected vertex groups, like Trimesh.body_count.
    parents = list(range(len(mesh.vertices)))

    def root(vertex):
        while parents[vertex] != vertex:
            parents[vertex] = parents[parents[vertex]]
            vertex = parents[vertex]
        return vertex

    for start, end in mesh.edges_unique.tolist():
        parents[root(end)] = root(start)
    return sum(vertex == parent for vertex, parent in enumerate(parents))


def largest_hull_normal(vertices):
    """Build the hull by adding points and combine the areas of coplanar triangles."""
    size = np.ptp(vertices, axis=0).max()
    if size == 0:
        return None
    points = (vertices - vertices[0]) / size
    tolerance = 1e-9

    # Start with a tetrahedron and keep its centroid as a known interior point.
    first = np.argmin(points[:, 0])
    second = np.argmax(np.linalg.norm(points - points[first], axis=1))
    line = points[second] - points[first]
    distances = np.linalg.norm(np.cross(line, points - points[first]), axis=1)
    third = np.argmax(distances)
    if distances[third] <= tolerance:
        return None
    normal = np.cross(line, points[third] - points[first])
    normal /= np.linalg.norm(normal)
    distances = (points - points[first]) @ normal
    fourth = np.argmax(np.abs(distances))
    if abs(distances[fourth]) <= tolerance:
        return normal if normal[2] <= 0 else -normal

    seed = {first, second, third, fourth}
    center = points[[first, second, third, fourth]].mean(axis=0)

    def planes(faces):
        triangles = points[faces]
        crosses = np.cross(triangles[:, 1] - triangles[:, 0], triangles[:, 2] - triangles[:, 0])
        magnitudes = np.linalg.norm(crosses, axis=1)
        valid = magnitudes > tolerance**2
        faces, crosses, magnitudes = faces[valid], crosses[valid], magnitudes[valid]
        normals = crosses / magnitudes[:, None]
        offsets = (normals * points[faces[:, 0]]).sum(axis=1)
        flip = normals @ center > offsets
        return faces, np.where(flip[:, None], -normals, normals), np.where(flip, -offsets, offsets), magnitudes / 2

    facets, normals, offsets, areas = planes(np.array([
        [first, second, third], [first, second, fourth],
        [first, third, fourth], [second, third, fourth],
    ]))
    # Shuffle to avoid rebuilding the hull at every point of a sorted input.
    for index in np.random.default_rng(0).permutation(len(points)):
        if index in seed:
            continue
        visible = normals @ points[index] - offsets > tolerance
        if not visible.any():
            continue
        # A horizon edge touches exactly one visible face.
        edges = Counter(
            tuple(sorted(edge))
            for a, b, c in facets[visible].tolist()
            for edge in ((a, b), (b, c), (c, a))
        )
        new_faces = np.array([[a, b, index] for (a, b), count in edges.items() if count == 1]).reshape(-1, 3)
        new_facets, new_normals, new_offsets, new_areas = planes(new_faces)
        facets = np.vstack((facets[~visible], new_facets))
        normals = np.vstack((normals[~visible], new_normals))
        offsets = np.concatenate((offsets[~visible], new_offsets))
        areas = np.concatenate((areas[~visible], new_areas))

    plane_keys = np.round(np.column_stack((normals, offsets)), 8)
    _, representatives, groups = np.unique(plane_keys, axis=0, return_index=True, return_inverse=True)
    facet_areas = np.bincount(groups, weights=areas)
    largest = representatives[np.isclose(facet_areas, facet_areas.max(), rtol=1e-9, atol=1e-12)]
    return normals[largest[np.argmin(normals[largest, 2])]]


def measure_orientation(mesh, name, down):
    # Fix yaw for the hull face by projecting X (or Y) onto its plane.
    axes = np.eye(3)
    if name in AXIS_NORMALS:
        x, y = axes[down == 0]
    else:
        horizontal = axes[0] if abs(down[0]) < 0.99 else axes[1]
        x = horizontal - np.dot(horizontal, down) * down
        x /= np.linalg.norm(x)
        y = np.cross(-down, x)

    height = mesh.vertices @ (-down)
    extents = np.array([np.ptp(mesh.vertices @ x), np.ptp(mesh.vertices @ y), np.ptp(height)])
    facing = mesh.face_normals @ down
    # All three vertices of a contact triangle must be close to the bed.
    contact = (height[mesh.faces].max(axis=1) - height.min() <= CONTACT_TOLERANCE) & (facing > 1e-9)
    overhang = (facing > MIN_OVERHANG_DOT + 1e-9) & ~contact
    return {
        "orientation": name,
        "down_normal": down.tolist(),
        "height_mm": float(extents[2]),
        "contact_mm2": float(mesh.area_faces[contact].sum()),
        "overhang_mm2": float(mesh.area_faces[overhang].sum()),
        "fits": bool(np.all(extents <= BUILD_VOLUME + 1e-9)),
    }


def inspect_model(path):
    mesh = trimesh.load_scene(path).to_mesh()
    if not len(mesh.faces) or not np.isfinite(mesh.vertices).all():
        raise ValueError("Le fichier ne contient aucun maillage exploitable.")

    bodies = body_count(mesh)
    mesh.fix_normals(multibody=bodies > 1)
    volume = abs(float(mesh.volume)) / 1000
    candidates = dict(AXIS_NORMALS)
    if (normal := largest_hull_normal(mesh.vertices)) is not None:
        candidates["largest-face"] = normal
    orientations = [measure_orientation(mesh, name, down) for name, down in candidates.items()]
    orientations.sort(key=lambda result: (not result["fits"], result["overhang_mm2"], -result["contact_mm2"]))
    return {
        "dimensions_mm": mesh.extents.tolist(),
        "volume_cm3": volume,
        "pla_grams": volume * 1.24,
        "petg_grams": volume * 1.27,
        "watertight": bool(mesh.is_watertight),
        "body_count": bodies,
        "orientations": orientations,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("model", type=Path, metavar="MODÈLE")
    parser.add_argument("--json", action="store_true", help="afficher les résultats au format JSON")
    args = parser.parse_args(argv)
    try:
        values = inspect_model(args.model)
    except (OSError, ValueError, ImportError) as error:
        parser.error(f"Impossible de lire le maillage ({error}).")
    if args.json:
        print(json.dumps(values, ensure_ascii=False, indent=4))
        return 0
    dimensions = " × ".join(f"{size:.2f}" for size in values["dimensions_mm"])
    print(f"Dimensions : {dimensions} mm")
    print(f"Volume : {values['volume_cm3']:.2f} cm³")
    print(f"Masse pleine estimée : {values['pla_grams']:.2f} g en PLA ou {values['petg_grams']:.2f} g en PETG")
    watertight = "oui" if values["watertight"] else "non (volume et masses indicatifs)"
    print(f"Maillage étanche : {watertight} | {values['body_count']} corps")
    for result in values["orientations"]:
        label = "plus grande face de l’enveloppe" if result["orientation"] == "largest-face" else result["orientation"]
        fit = "tient" if result["fits"] else "hors gabarit"
        print(
            f"{label} | hauteur {result['height_mm']:.2f} mm | "
            f"contact {result['contact_mm2']:.2f} mm² | "
            f"surplomb {result['overhang_mm2']:.2f} mm² | {fit}"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
