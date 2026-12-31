"""Toon rendering: a 3D model (atoms of a structure, or a body of simple parts) drawn as flat vector regions."""

import re

import numpy as np

from benchanalyst.schematics import toon as T


def _pdb():
    """Two small helical chains and a ligand, written as PDB text (a made-up model)."""
    lines, n = [], 1
    for ch, x0 in (("A", 0.0), ("B", 14.0)):
        for i in range(40):
            t = i * 1.7
            x, y, z = x0 + 5 * np.cos(t), i * 1.5, 5 * np.sin(t)
            lines.append(f"ATOM  {n:5d}  CA  ALA {ch}{i + 1:4d}    {x:8.3f}{y:8.3f}{z:8.3f}  1.00  0.00           C")
            n += 1
    lines.append(f"HETATM{n:5d}  C1  LIG C   1    {7.0:8.3f}{30.0:8.3f}{6.0:8.3f}  1.00  0.00           C")
    return "COMPND    MOL_ID: 1;\nCOMPND   2 MOLECULE: TOY;\nCOMPND   3 CHAIN: A, B;\n" + "\n".join(lines) + "\nEND\n"


def test_structure_reads_and_groups_identical_chains():
    st = T.read_pdb(_pdb())
    assert len(st.xyz) == 81 and st.entity == {"A": 1, "B": 1} and st.names[1] == "TOY"
    names, part = T.structure_parts(st, "entity")
    assert names == ["e1", "ligand"]
    names, part = T.structure_parts(st, "chain")
    assert names == ["A", "B", "ligand"] and part.max() == 2


def test_structure_draws_as_vector_regions_with_a_part_on_each():
    st = T.read_pdb(_pdb())
    for detail in ("atoms", "residues", "blob"):
        svg, _ = T.draw_structure(st, ["#3A84CA", "#C25D56", "#E8C380"], by="chain", detail=detail, size=300)
        assert svg.startswith("<svg") and "<image" not in svg
        parts = set(re.findall(r'data-part="([^"]+)"', svg))
        assert {"A", "B"} <= parts
        assert 'data-tone="outline"' in svg and 'data-tone="line"' in svg


def test_a_new_view_is_a_new_rotation():
    st = T.read_pdb(_pdb())
    a, _ = T.draw_structure(st, ["#3A84CA", "#C25D56"], by="chain", size=240)
    b, _ = T.draw_structure(st, ["#3A84CA", "#C25D56"], by="chain", size=240, yaw=90)
    assert a != b


def test_body_of_parts_draws_each_part_in_its_colour():
    parts = [T.Part(T.ELL, "body", (0, 10, 0), (20, 12, 12), k=6),
             T.Part(T.CONE, "tail", (-18, 8, 0), (-50, 2, 0), 3, 1, k=1),
             T.Part(T.ELL, "eye", (16, 14, 8), (2, 2, 2), k=0.3)]
    cols = {"body": "#DCD7CF", "tail": "#EBC0B6", "eye": "#2E2A2A"}
    for yaw, pitch in ((0, 0), (-35, 20), (0, 89)):
        svg = T.draw_body(parts, cols, yaw=yaw, pitch=pitch, size=260)
        drawn = set(re.findall(r'data-part="([^"]+)"', svg))
        assert {"body", "tail"} <= drawn
        assert "#DCD7CF" in svg and "#EBC0B6" in svg


def test_symmetry_axis_of_a_ring_points_through_it():
    rows, n = [], 1
    for k in range(5):                                   # five identical chains on a ring about z
        a = 2 * np.pi * k / 5
        for i in range(60):
            x, y, z = 20 * np.cos(a) + np.cos(i), 20 * np.sin(a) + np.sin(i), i * 0.4
            rows.append(f"ATOM  {n:5d}  CA  ALA {'ABCDE'[k]}{i + 1:4d}    {x:8.3f}{y:8.3f}{z:8.3f}  1.00  0.00           C")
            n += 1
    head = "COMPND    MOL_ID: 1;\nCOMPND   3 CHAIN: A, B, C, D, E;\n"
    ax = T.symmetry_axis(T.read_pdb(head + "\n".join(rows) + "\nEND\n"))
    assert ax is not None and abs(abs(ax[2]) - 1) < 0.05


def test_a_neck_between_two_convex_parts_gets_a_fold_line():
    parts = [T.Part(T.ELL, "body", (0, 10, 0), (20, 12, 12), k=3),
             T.Part(T.ELL, "body", (26, 14, 0), (10, 8, 8), k=3)]
    on = T.draw_body(parts, {"body": "#DCD7CF"}, size=300)
    off = T.draw_body(parts, {"body": "#DCD7CF"}, size=300, folds=0)
    assert 'data-tone="fold"' in on and 'data-tone="fold"' not in off


def test_a_single_round_body_has_no_fold():
    svg = T.draw_body([T.Part(T.ELL, "body", (0, 0, 0), (20, 14, 14))], {"body": "#DCD7CF"}, size=300)
    assert 'data-tone="fold"' not in svg


def test_shaded_modes_draw_light_and_shade_without_inner_lines():
    st = T.read_pdb(_pdb())
    for mode in ("soft", "occlusion", "bands"):
        svg, _ = T.draw_structure(st, ["#3A84CA", "#C25D56"], by="chain", detail="residues", size=300, shade=mode)
        assert 'data-tone="line"' not in svg and 'data-tone="fold"' not in svg
        edges = set(re.findall(r'data-tone="outline" d="[^"]*" fill="([^"]+)"', svg))
        assert len(edges) >= 2 and not edges & {"#000000", "#2B2B33"}     # each part outlined in its own deep tone


def test_occlusion_finds_the_part_tucked_behind_another():
    parts = [T.Part(T.ELL, "back", (0, 0, 0), (30, 30, 6), k=0.1),
             T.Part(T.ELL, "front", (0, 0, 16), (10, 10, 6), k=0.1)]
    buf = T.render_body(parts, size=240)
    ao = T.occlusion(buf)
    back, front = buf.parts.index("back"), buf.parts.index("front")
    H, W = buf.part.shape
    yy, xx = np.mgrid[:H, :W]
    near = (buf.part == back) & (np.hypot(xx - W / 2, yy - H / 2) < W / 4)
    far = (buf.part == back) & ~near
    assert ao[near].mean() > 2 * ao[far].mean()          # the plate just round the front disc is shut in
    assert ao[buf.part == front].mean() < ao[near].mean()


def test_a_part_between_the_light_and_another_casts_a_shadow_on_it():
    light = np.array([-0.45, 0.6, 0.66])
    light /= np.linalg.norm(light)
    xyz = np.array([[0.0, 0.0, 0.0], 14.0 * light])                      # a small ball toward the light
    rad = np.array([8.0, 4.0])
    sh = T.cast_shadow(xyz, rad, size=200)
    alone = T.cast_shadow(xyz[:1], rad[:1], size=200)
    assert (sh > 0.5).mean() > 1.3 * (alone > 0.5).mean()   # the big ball's dark side, and now the small one's shadow
    st = T.read_pdb(_pdb())
    svg, _ = T.draw_structure(st, ["#3A84CA", "#C25D56"], by="chain", detail="atoms", size=300, shade="lit")
    assert 'data-tone="shadow"' in svg and 'data-tone="line"' not in svg


def test_a_body_casts_its_shadow_on_the_ground_beneath_it():
    ball = [T.Part(T.ELL, "body", (0, 12, 0), (10, 8, 6), k=1)]
    faces = T.ground_shadow(ball)
    assert len(faces) == 1
    pts = np.array(faces[0]["pts"])
    assert np.allclose(pts[:, 1], pts[0, 1]) and abs(pts[0, 1]) < 0.2          # flat, on the floor
    assert pts[:, 0].max() - pts[:, 0].min() > 18                               # about the body's size
    assert T.ground_shadow(ball, skip=("body",)) == []
