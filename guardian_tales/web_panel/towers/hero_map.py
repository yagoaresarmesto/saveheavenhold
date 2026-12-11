# SPDX-License-Identifier: Apache-2.0
"""Project native Hero Tower meshes and their element-specific textures into panel rooms."""

import math
from functools import lru_cache
from io import BytesIO
from threading import Lock

from guardian_tales.panel_common.art_cache import cached_art
from guardian_tales.panel_common.artwork import decoder_available, world_point

_lock = Lock()


@lru_cache(maxsize=2)
def _scene(path, common, stamp):
    import UnityPy
    from UnityPy.helpers.MeshHelper import MeshHandler

    env = UnityPy.load(path.read_bytes())
    objects = list(env.objects)
    # Room prefabs reference meshes in the shared bundle through external pointers.
    env.load_file(common.read_bytes())
    transforms = {o.path_id: o.read() for o in objects if o.type.name == "Transform"}
    by_game = {t.m_GameObject.path_id: t for t in transforms.values()}
    games = {o.path_id: o.read() for o in objects if o.type.name == "GameObject"}
    filters = {}
    for obj in objects:
        if obj.type.name == "MeshFilter":
            component = obj.read()
            filters[component.m_GameObject.path_id] = component.m_Mesh

    meshes, textures, rooms = {}, {}, {}
    for obj in objects:
        if obj.type.name != "MeshRenderer":
            continue
        renderer = obj.read()
        game = renderer.m_GameObject.path_id
        node = by_game.get(game)
        names = []
        while node and games[node.m_GameObject.path_id].m_IsActive:
            names.append(games[node.m_GameObject.path_id].m_Name)
            node = transforms.get(node.m_Father.path_id)
        if node or not names or not names[-1].startswith("room_") or not renderer.m_Enabled:
            continue
        room = names[-1]
        scenery = "deco" in names
        if scenery:
            if room != "room_battle" or names[0] != "deco_1":
                continue
            room = "scenery"
        mesh = filters.get(game)
        if not mesh or not mesh.path_id or not renderer.m_Materials:
            continue
        material = renderer.m_Materials[0]
        if material.file_id or not material.path_id:
            continue
        material = material.read()
        if not material.m_Name.startswith(("hero_tower_", "tile_base_")):
            continue
        if material.m_Name not in textures:
            atlas = dict(material.m_SavedProperties.m_TexEnvs)["_MainTex"].m_Texture.read().image
            textures[material.m_Name] = atlas.convert("RGB")
        if mesh.path_id not in meshes:
            geometry = MeshHandler(mesh.read())
            geometry.process()
            meshes[mesh.path_id] = (
                geometry.m_Vertices,
                geometry.m_UV0,
                geometry.get_triangles()[0],
            )
        verts, uvs, triangles = meshes[mesh.path_id]
        transform = by_game[game]
        points = [world_point(transform, transforms, vertex) for vertex in verts]
        if scenery:
            cx, cy, cz = world_point(transform, transforms, (0, 0, 0))
            points = [(x - cx, y - cy, z - cz) for x, y, z in points]
        screen = [
            (208 + 16 * (x + z), 158 + 8 * (x - z) - 19.57 * y, x - z + 0.8165 * y)
            for x, y, z in points
        ]
        rooms.setdefault(room, []).append((screen, uvs, triangles, textures[material.m_Name]))
    return rooms


def _draw_triangle(points, coords, atlas, canvas, depths):
    """Orthographic barycentric interpolation supplies texture coordinates and per-pixel depth."""
    (ax, ay, az), (bx, by, bz), (cx, cy, cz) = points
    dx, dy, ex, ey = bx - ax, by - ay, cx - ax, cy - ay
    determinant = dx * ey - dy * ex
    if abs(determinant) < 0.01:
        return
    (u, v), (ub, vb), (uc, vc) = coords
    w, h = atlas.size
    pixels = atlas.load()
    xmin = max(0, math.floor(min(ax, bx, cx)))
    xmax = min(canvas.width, math.ceil(max(ax, bx, cx)))
    output = canvas.load()
    for y in range(
        max(0, math.floor(min(ay, by, cy))), min(canvas.height, math.ceil(max(ay, by, cy)))
    ):
        py = y + 0.5 - ay
        for x in range(xmin, xmax):
            px = x + 0.5 - ax
            s, t = (px * ey - py * ex) / determinant, (py * dx - px * dy) / determinant
            if s < 0 or t < 0 or s + t > 1:
                continue
            z = az + s * (bz - az) + t * (cz - az)
            index = y * canvas.width + x
            if z >= depths[index]:
                depths[index] = z
                tx = math.floor(w * (u + s * (ub - u) + t * (uc - u))) % w
                ty = math.floor(h * (1 - v - s * (vb - v) - t * (vc - v))) % h
                output[x, y] = (*pixels[tx, ty], 255)


def image(references, *, theme, room):
    root = (
        references.directory.parent
        / "resources/files/AssetBundles/Android/ondemand/hero_tower/worldmap"
    )
    path, common = root / ("worldmap_" + theme), root / "common"
    if not decoder_available() or not (path.is_file() and common.is_file()):
        raise FileNotFoundError("Hero Tower map artwork is unavailable")
    stamp = tuple((st.st_mtime_ns, st.st_size) for st in (path.stat(), common.stat()))

    def render():
        from PIL import Image

        with _lock:
            layers = _scene(path, common, stamp)[room]
        canvas = Image.new("RGBA", (432, 304))
        depths = [-math.inf] * (canvas.width * canvas.height)
        for points, coords, triangles, atlas in layers:
            for a, b, c in triangles:
                _draw_triangle(
                    (points[a], points[b], points[c]),
                    (coords[a], coords[b], coords[c]),
                    atlas,
                    canvas,
                    depths,
                )
        if room == "scenery":
            canvas = canvas.crop(canvas.getbbox())
        output = BytesIO()
        canvas.save(output, format="PNG")
        return output.getvalue()

    return cached_art(path, ("hero-tower-v1", room), stamp, render)
