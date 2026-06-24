import argparse
import struct
import sys
from collections import deque

import numpy as np


# ---------------------------------------------------------------------------
# 1. Uvoz STL
# ---------------------------------------------------------------------------

def load_stl(path):
    with open(path, "rb") as f:
        head = f.read(80)
        n_bytes = f.read(4)
        is_binary = False
        if len(n_bytes) == 4:
            n = struct.unpack("<I", n_bytes)[0]
            f.seek(0, 2)
            size = f.tell()
            if size == 84 + n * 50:
                is_binary = True
        if is_binary:
            return _load_binary(path, n)
        return _load_ascii(path)


def _load_binary(path, n):
    tris = np.zeros((n, 3, 3), dtype=np.float64)
    normals = np.zeros((n, 3), dtype=np.float64)
    with open(path, "rb") as f:
        f.seek(84)
        for i in range(n):
            data = f.read(50)
            vals = struct.unpack("<12fH", data)
            normals[i] = vals[0:3]
            tris[i] = np.array(vals[3:12]).reshape(3, 3)
    return tris, normals


def _load_ascii(path):
    tris, normals = [], []
    cur_verts, cur_n = [], None
    with open(path, "r", encoding="utf-8", errors="ignore") as f:
        for line in f:
            t = line.strip()
            if t.startswith("facet normal"):
                p = t.split()
                cur_n = [float(p[2]), float(p[3]), float(p[4])]
                cur_verts = []
            elif t.startswith("vertex"):
                p = t.split()
                cur_verts.append([float(p[1]), float(p[2]), float(p[3])])
            elif t.startswith("endfacet"):
                if len(cur_verts) == 3:
                    tris.append(cur_verts)
                    normals.append(cur_n if cur_n is not None else [0, 0, 0])
    return np.array(tris, dtype=np.float64), np.array(normals, dtype=np.float64)


# ---------------------------------------------------------------------------
# 2. Vodotesnost površja
# ---------------------------------------------------------------------------

def check_watertight(triangles, snap=1e-5):
    edge_counts = {}

    def key(p):
        return (
            int(round(p[0] / snap)),
            int(round(p[1] / snap)),
            int(round(p[2] / snap)),
        )

    for tri in triangles:
        keys = [key(v) for v in tri]
        for i in range(3):
            a, b = keys[i], keys[(i + 1) % 3]
            e = (a, b) if a < b else (b, a)
            edge_counts[e] = edge_counts.get(e, 0) + 1

    bad = {e: c for e, c in edge_counts.items() if c != 2}
    return len(bad) == 0, edge_counts, bad


# ---------------------------------------------------------------------------
# 3. Vokselizacija površja
# ---------------------------------------------------------------------------

# Indeksi vogalov voksla: bit 0 = x, bit 1 = y, bit 2 = z.
# 12 robov voksla — pari indeksov, ki se razlikujejo v enem bitu.
_VOXEL_EDGE_PAIRS = [
    (0, 1), (2, 3), (4, 5), (6, 7),  # x-smer
    (0, 2), (1, 3), (4, 6), (5, 7),  # y-smer
    (0, 4), (1, 5), (2, 6), (3, 7),  # z-smer
]


def _voxel_corners(vmin, vmax):
    return np.array([
        [vmin[0], vmin[1], vmin[2]],
        [vmax[0], vmin[1], vmin[2]],
        [vmin[0], vmax[1], vmin[2]],
        [vmax[0], vmax[1], vmin[2]],
        [vmin[0], vmin[1], vmax[2]],
        [vmax[0], vmin[1], vmax[2]],
        [vmin[0], vmax[1], vmax[2]],
        [vmax[0], vmax[1], vmax[2]],
    ])


def _plane_voxel_intersection(n_vec, d, corners, eps=1e-9):
    """Vrne seznam presečišč ravnine n·x + d = 0 z robovi voksla."""
    sd = corners @ n_vec + d
    pts = []
    for ia, ib in _VOXEL_EDGE_PAIRS:
        da, db = sd[ia], sd[ib]
        a, b = corners[ia], corners[ib]
        if abs(da) < eps and abs(db) < eps:
            pts.append(a)
            pts.append(b)
        elif abs(da) < eps:
            pts.append(a)
        elif abs(db) < eps:
            pts.append(b)
        elif da * db < 0:
            t = -da / (db - da)
            pts.append(a + t * (b - a))
    return _dedupe(pts, 1e-7)


def _dedupe(pts, eps):
    out = []
    for p in pts:
        dup = False
        for q in out:
            if abs(p[0] - q[0]) < eps and abs(p[1] - q[1]) < eps and abs(p[2] - q[2]) < eps:
                dup = True
                break
        if not dup:
            out.append(np.asarray(p))
    return out


def _is_voxel_face(pts, vmin, vmax, eps=1e-7):
    """Ali 4 točke ležijo vse na isti stranici voksla?"""
    if len(pts) != 4:
        return False
    arr = np.array(pts)
    for axis in range(3):
        for val in (vmin[axis], vmax[axis]):
            if np.all(np.abs(arr[:, axis] - val) < eps):
                return True
    return False


def _project_to_plane(points_3d, origin, x_hat, y_hat):
    rel = np.asarray(points_3d) - origin
    return np.column_stack((rel @ x_hat, rel @ y_hat))


def _convex_hull_2d(pts, eps=1e-9):
    """Andrewov monotoni veriži algoritem — vrne oglišča v CCW redu."""
    pts = sorted({(round(p[0] / eps), round(p[1] / eps)): tuple(p) for p in pts}.values())
    if len(pts) <= 1:
        return np.array(pts)

    def cross(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])

    lower = []
    for p in pts:
        while len(lower) >= 2 and cross(lower[-2], lower[-1], p) <= 0:
            lower.pop()
        lower.append(p)
    upper = []
    for p in reversed(pts):
        while len(upper) >= 2 and cross(upper[-2], upper[-1], p) <= 0:
            upper.pop()
        upper.append(p)
    return np.array(lower[:-1] + upper[:-1])


def _convex_polygons_overlap(p1, p2, eps=1e-9):
    """SAT za dva konveksna mnogokotnika; True le pri pravem (ne-točkovnem) preseku."""
    for poly in (p1, p2):
        m = len(poly)
        for i in range(m):
            a, b = poly[i], poly[(i + 1) % m]
            ex, ey = b[0] - a[0], b[1] - a[1]
            ln = (ex * ex + ey * ey) ** 0.5
            if ln < eps:
                continue
            ax, ay = -ey / ln, ex / ln
            proj1 = p1[:, 0] * ax + p1[:, 1] * ay
            proj2 = p2[:, 0] * ax + p2[:, 1] * ay
            if proj1.max() <= proj2.min() + eps or proj2.max() <= proj1.min() + eps:
                return False
    return True


def _triangle_voxel_intersect(tri, vmin, vmax):
    """Eksaktni test: ali se trikotnik in voksel sekata (po algoritmu iz naloge)."""
    v0, v1, v2 = tri[0], tri[1], tri[2]
    n_vec = np.cross(v1 - v0, v2 - v0)
    n_norm = np.linalg.norm(n_vec)
    if n_norm < 1e-14:
        return False
    n_vec = n_vec / n_norm
    d = -n_vec @ v0

    corners = _voxel_corners(vmin, vmax)
    inter = _plane_voxel_intersection(n_vec, d, corners)
    if len(inter) < 3:
        return False
    if _is_voxel_face(inter, vmin, vmax):
        return False

    # Preslikava 3D → 2D: izberemo bazo v ravnini trikotnika.
    if abs(n_vec[2]) < 0.9:
        a = np.array([0.0, 0.0, 1.0])
    else:
        a = np.array([1.0, 0.0, 0.0])
    x_hat = np.cross(a, n_vec)
    x_hat /= np.linalg.norm(x_hat)
    y_hat = np.cross(n_vec, x_hat)

    I_2d = _project_to_plane(inter, v0, x_hat, y_hat)
    T_2d = _project_to_plane([v0, v1, v2], v0, x_hat, y_hat)

    I_hull = _convex_hull_2d(I_2d)
    if len(I_hull) < 3:
        return False

    e1 = T_2d[1] - T_2d[0]
    e2 = T_2d[2] - T_2d[0]
    if e1[0] * e2[1] - e1[1] * e2[0] < 0:
        T_2d = T_2d[::-1]

    return _convex_polygons_overlap(T_2d, I_hull)


def voxelize_surface(triangles, voxel_size):
    pts = triangles.reshape(-1, 3)
    # Poljubno izbran odmik (vrednost ni izpeljana, le ne sme biti 0 ali preprost
    # ulomek) prepreči poravnavo mreže z osno-poravnanimi ploskvami modela —
    # sicer algoritem (§4.1.1, Slika 1d) take ravnine zavrže kot "samo dotik".
    jitter = voxel_size * 0.137
    bbox_min = pts.min(axis=0) - voxel_size - jitter
    bbox_max = pts.max(axis=0) + voxel_size + jitter

    dims = np.ceil((bbox_max - bbox_min) / voxel_size).astype(int) + 1
    grid = np.zeros(tuple(dims), dtype=np.uint8)
    origin = bbox_min

    for tri in triangles:
        tmin = tri.min(axis=0)
        tmax = tri.max(axis=0)
        imin = np.floor((tmin - origin) / voxel_size).astype(int)
        imax = np.floor((tmax - origin) / voxel_size).astype(int)
        imin = np.maximum(imin, 0)
        imax = np.minimum(imax, dims - 1)
        for ix in range(imin[0], imax[0] + 1):
            for iy in range(imin[1], imax[1] + 1):
                for iz in range(imin[2], imax[2] + 1):
                    if grid[ix, iy, iz] == 1:
                        continue
                    vmin = origin + np.array([ix, iy, iz]) * voxel_size
                    vmax = vmin + voxel_size
                    if _triangle_voxel_intersect(tri, vmin, vmax):
                        grid[ix, iy, iz] = 1
    return grid, origin


# ---------------------------------------------------------------------------
# 4. Vokselizacija notranjosti (poplavljanje)
# ---------------------------------------------------------------------------

def _flood_fill(grid, start, fill_val, match_val):
    if grid[start] != match_val:
        return 0
    dx, dy, dz = grid.shape
    q = deque([start])
    grid[start] = fill_val
    count = 0
    while q:
        x, y, z = q.popleft()
        count += 1
        for nx, ny, nz in (
            (x + 1, y, z), (x - 1, y, z),
            (x, y + 1, z), (x, y - 1, z),
            (x, y, z + 1), (x, y, z - 1),
        ):
            if 0 <= nx < dx and 0 <= ny < dy and 0 <= nz < dz:
                if grid[nx, ny, nz] == match_val:
                    grid[nx, ny, nz] = fill_val
                    q.append((nx, ny, nz))
    return count


def _has_neighbor_with(grid, idx, val):
    x, y, z = idx
    dx, dy, dz = grid.shape
    for nx, ny, nz in (
        (x + 1, y, z), (x - 1, y, z),
        (x, y + 1, z), (x, y - 1, z),
        (x, y, z + 1), (x, y, z - 1),
    ):
        if 0 <= nx < dx and 0 <= ny < dy and 0 <= nz < dz:
            if grid[nx, ny, nz] == val:
                return True
    return False


def voxelize_interior(grid):
    """Klasifikacija po algoritmu iz Slika 2.
    1=lupina, 2=zunanja okolica, 3=zunanja lupina, 4=notranjost, 5=vrzel.
    Vrne grid s končnimi 0/1 oznakami (snov/zrak)."""
    g = grid.copy().astype(np.int8)

    # (b) Zunanja okolica iz vogala.
    _flood_fill(g, (0, 0, 0), 2, 0)

    # (c) Zunanja lupina — vsi voksli z oznako 1, ki mejijo na 2.
    dx, dy, dz = g.shape
    seed = None
    for x in range(dx):
        for y in range(dy):
            for z in range(dz):
                if g[x, y, z] == 1 and _has_neighbor_with(g, (x, y, z), 2):
                    seed = (x, y, z)
                    break
            if seed:
                break
        if seed:
            break
    if seed is not None:
        # poplavljamo voksle lupine (1), ki so povezani preko 1-1 sosednosti.
        _flood_fill(g, seed, 3, 1)

    # (d) Preostala 0-območja: če meji na 3 → notranjost (4), sicer vrzel (5).
    for x in range(dx):
        for y in range(dy):
            for z in range(dz):
                if g[x, y, z] == 0:
                    # Najprej preverimo, ali se to območje dotika zunanje lupine.
                    # Med poplavljanjem zberemo voksle, da naknadno označimo.
                    region = []
                    touches_shell = False
                    q = deque([(x, y, z)])
                    g[x, y, z] = -1  # začasna oznaka
                    while q:
                        cx, cy, cz = q.popleft()
                        region.append((cx, cy, cz))
                        for nx, ny, nz in (
                            (cx + 1, cy, cz), (cx - 1, cy, cz),
                            (cx, cy + 1, cz), (cx, cy - 1, cz),
                            (cx, cy, cz + 1), (cx, cy, cz - 1),
                        ):
                            if 0 <= nx < dx and 0 <= ny < dy and 0 <= nz < dz:
                                v = g[nx, ny, nz]
                                if v == 0:
                                    g[nx, ny, nz] = -1
                                    q.append((nx, ny, nz))
                                elif v == 3:
                                    touches_shell = True
                    label = 4 if touches_shell else 5
                    for p in region:
                        g[p] = label

    # (e) Preštevilčenje: 1,3,4 → 1 (snov); 2,5 → 0 (zrak).
    out = np.zeros_like(g, dtype=np.uint8)
    out[(g == 1) | (g == 3) | (g == 4)] = 1
    return out, g  # vrnemo še vmesno klasifikacijo za diagnostiko


# ---------------------------------------------------------------------------
# 5. Volumen
# ---------------------------------------------------------------------------

def compute_volume(grid_filled, voxel_size):
    return int(grid_filled.sum()) * (voxel_size ** 3)


# ---------------------------------------------------------------------------
# 6. Vizualizacija
# ---------------------------------------------------------------------------

def visualize_triangles(triangles):
    import matplotlib.pyplot as plt
    from mpl_toolkits.mplot3d.art3d import Poly3DCollection, Line3DCollection

    fig = plt.figure(figsize=(10, 8))
    ax = fig.add_subplot(111, projection="3d")

    faces = Poly3DCollection(triangles, facecolor=(0.6, 0.8, 1.0, 0.55), edgecolor="none")
    ax.add_collection3d(faces)

    edges = []
    for tri in triangles:
        for i in range(3):
            edges.append([tri[i], tri[(i + 1) % 3]])
    lines = Line3DCollection(edges, colors=(0.05, 0.05, 0.05, 1.0), linewidths=0.5)
    ax.add_collection3d(lines)

    pts = triangles.reshape(-1, 3)
    mn = pts.min(axis=0)
    mx = pts.max(axis=0)
    ax.set_xlim(mn[0], mx[0])
    ax.set_ylim(mn[1], mx[1])
    ax.set_zlim(mn[2], mx[2])
    try:
        ax.set_box_aspect((mx - mn))
    except Exception:
        pass
    ax.set_title(f"Trikotniški model ({len(triangles)} trikotnikov)")
    plt.tight_layout()
    plt.show()


def visualize_voxels(grid_filled, origin, voxel_size, classification=None):
    import matplotlib.pyplot as plt

    fig = plt.figure(figsize=(11, 8))
    ax = fig.add_subplot(111, projection="3d")

    if classification is not None:
        colors = np.empty(grid_filled.shape + (4,), dtype=float)
        # mapiramo vmesne oznake na barve, da se vidi razlika med lupino in notranjostjo
        mask_shell = classification == 1
        mask_outer_shell = classification == 3
        mask_inside = classification == 4
        # vse skupaj snovne
        filled = mask_shell | mask_outer_shell | mask_inside
        colors[mask_shell] = (0.85, 0.30, 0.30, 0.95)
        colors[mask_outer_shell] = (0.30, 0.55, 0.90, 0.85)
        colors[mask_inside] = (0.95, 0.85, 0.35, 0.55)
    else:
        filled = grid_filled.astype(bool)
        colors = np.zeros(filled.shape + (4,), dtype=float)
        colors[filled] = (0.30, 0.55, 0.90, 0.85)

    ax.voxels(filled, facecolors=colors, edgecolor=(0.1, 0.1, 0.1, 0.3), linewidth=0.2)
    dims = np.array(grid_filled.shape)
    ax.set_title(f"Vokselski model ({int(filled.sum())} snovnih vokslov, voxel = {voxel_size})")
    try:
        ax.set_box_aspect(dims)
    except Exception:
        pass
    plt.tight_layout()
    plt.show()


# ---------------------------------------------------------------------------
# 7. CLI
# ---------------------------------------------------------------------------

def main():
    p = argparse.ArgumentParser(description="Geometrijska analiza ohišja naprave (STL).")
    p.add_argument("stl", nargs="?", default="ohisje_naprave.stl", help="Pot do STL.")
    p.add_argument("--voxel", type=float, default=2.0, help="Velikost voksla (privzeto 2.0).")
    p.add_argument("--no-vis", action="store_true", help="Brez grafike.")
    p.add_argument("--only", choices=["mesh", "watertight", "voxel", "volume"],
                   help="Izvedi samo izbrani korak.")
    args = p.parse_args()

    print(f"[1/4] Nalagam STL: {args.stl}")
    tris, _ = load_stl(args.stl)
    print(f"      Število trikotnikov: {len(tris)}")
    pts = tris.reshape(-1, 3)
    print(f"      AABB: min={pts.min(axis=0)} max={pts.max(axis=0)}")

    if args.only in (None, "mesh") and not args.no_vis:
        visualize_triangles(tris)
    if args.only == "mesh":
        return

    print("[2/4] Preverjanje vodotesnosti …")
    ok, edges, bad = check_watertight(tris)
    print(f"      Skupaj robov: {len(edges)}")
    if ok:
        print("      Površje je VODOTESNO (vsak rob v natanko dveh trikotnikih).")
    else:
        print(f"      NI vodotesno: {len(bad)} robov s sodim/lihim številom != 2.")
        for e, c in list(bad.items())[:5]:
            print(f"        rob s pojavnostjo {c}: {e}")
    if args.only == "watertight":
        return

    print(f"[3/4] Vokselizacija (voxel = {args.voxel}) …")
    grid_surface, origin = voxelize_surface(tris, args.voxel)
    print(f"      Mreža: {grid_surface.shape}, povšrinskih vokslov: {int(grid_surface.sum())}")
    grid_filled, classification = voxelize_interior(grid_surface)
    print(f"      Snovnih vokslov (s polnitvijo notranjosti): {int(grid_filled.sum())}")

    if args.only in (None, "voxel") and not args.no_vis:
        visualize_voxels(grid_filled, origin, args.voxel, classification=classification)
    if args.only == "voxel":
        return

    print("[4/4] Izračun prostornine …")
    V = compute_volume(grid_filled, args.voxel)
    print(f"      Prostornina (ocena, voxel={args.voxel}): {V:.3f} enot^3")


if __name__ == "__main__":
    main()
