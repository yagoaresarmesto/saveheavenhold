# SPDX-License-Identifier: Apache-2.0
"""Render isometric Tower rooms from each tower's installed prefabs."""

from functools import lru_cache
from io import BytesIO
from threading import Lock

from guardian_tales.panel_common.art_cache import cached_art
from guardian_tales.panel_common.artwork import decoder_available

MARKERS = {
    "boss": "type_boss",
    "battle": "type_battle",
    "puzzle": "type_puzzle",
    "run": "type_puzzle",
    "battlepuzzle": "type_puzzle",
    "stage": "type_base",
}
ROOMS = {"room_battle", "room_boss", "room_puzzle", "room_start", "room_end"}
IMAGES = (*sorted(ROOMS), "table", *MARKERS)
_lock = Lock()


@lru_cache(maxsize=2)
def _pieces(path, stamp, bundle, glow_color):
    """Project the game-piece meshes onto the front of each room."""
    import math

    import UnityPy
    from PIL import Image, ImageDraw
    from UnityPy.helpers.MeshHelper import MeshHandler

    base_color, figure_color = (
        ((31, 143, 111), (70, 115, 116)) if bundle == "type_b" else ((156, 99, 50), (135, 80, 51))
    )
    figure_meshes = {kind: "piece_" + kind for kind in ("battle", "puzzle", "boss")}
    if glow_color:
        # The elemental prefabs use the HAL model family, with the elite in the puzzle slot.
        figure_meshes = {
            "battle": "piece_hal",
            "puzzle": "piece_hal_elite",
            "boss": "piece_hal_boss",
        }
        base_color = tuple(round(35 + c * 0.17) for c in glow_color)
        figure_color = tuple(round(38 + c * 0.10) for c in glow_color)
    meshes = {}
    names = {"piece_target", *figure_meshes.values()}
    for obj in UnityPy.load(path.read_bytes()).objects:
        if obj.type.name == "Mesh" and obj.peek_name() in names:
            mesh = MeshHandler(obj.read())
            mesh.process()
            meshes[obj.peek_name()] = (mesh.m_Vertices, mesh.get_triangles()[0])

    result = {}
    for kind, figure in figure_meshes.items():
        faces = []
        for name, lift in (("piece_target", 0), (figure, 0.54)):
            verts, triangles = meshes[name]
            # Tip the miniature onto its side as on the in-game tabletop.
            points = [(y + lift, 1.15 - x, z) for x, y, z in verts]
            projected = [
                (round(2 * (24 + (x + z) * 16)), round(2 * (46 + (x - z) * 8 - y * 19.57)))
                for x, y, z in points
            ]
            for a, b, c in triangles:
                u, v, w = points[a], points[b], points[c]
                ax, ay, az = (v[i] - u[i] for i in range(3))
                bx, by, bz = (w[i] - u[i] for i in range(3))
                nx, ny, nz = ay * bz - az * by, az * bx - ax * bz, ax * by - ay * bx
                length = math.sqrt(nx * nx + ny * ny + nz * nz)
                if not length:
                    continue
                # Orient the visible face toward the camera before lighting.
                sign = 1 if nx + 0.82 * ny - nz > 0 else -1
                light = max(0, sign * (-0.36 * nx + 0.83 * ny - 0.43 * nz) / length)
                shade = 0.42 + 0.58 * light
                color = figure_color if lift else base_color
                depth = sum(x + 0.82 * y - z for x, y, z in (u, v, w))
                faces.append(
                    (
                        depth,
                        [projected[a], projected[b], projected[c]],
                        tuple(round(val * shade) for val in color),
                    )
                )
        icon = Image.new("RGBA", (224, 180))
        draw = ImageDraw.Draw(icon)
        draw.ellipse((26, 83, 153 if kind == "boss" else 115, 116), fill=(40, 26, 31, 72))
        for _, poly, color in sorted(faces, key=lambda face: face[0]):
            draw.polygon(poly, fill=color)
        if glow_color:
            # Centers of the emissive eyes in the source piece prefabs, before tipping the piece.
            eyes = {
                "battle": [(0, 1.96, -0.15, 1)],
                "puzzle": [(0, 1.96, -0.15, 1), (0, 0.92, -0.15, 1)],
                "boss": [
                    (0, 2.22, -0.29, 1.64),
                    (0.60, 0.65, -0.41, 0.75),
                    (-0.60, 0.55, -0.50, 0.54),
                ],
            }
            for px, py, z, scale in eyes[kind]:
                x, y = py + 0.54, 1.15 - px
                cx, cy = 2 * (24 + (x + z) * 16), 2 * (46 + (x - z) * 8 - y * 19.57)
                rx, ry = 5 * scale, 4 * scale
                draw.ellipse((cx - rx, cy - ry, cx + rx, cy + ry), fill=glow_color)
        result["room_" + kind] = icon.resize((112, 90), Image.Resampling.LANCZOS)
    return result


@lru_cache(maxsize=2)
def _board(path, stamp):
    import UnityPy
    from PIL import Image, ImageDraw

    objects = list(UnityPy.load(path.read_bytes()).objects)
    sprites = {}
    textures = {}
    transforms = {}
    parents = {}
    games = {}
    for obj in objects:
        if obj.type.name == "Sprite":
            sprite = obj.read()
            sprites[obj.path_id] = (sprite.m_Name, sprite.image.convert("RGBA"), sprite.m_Pivot)
        elif obj.type.name == "Texture2D" and obj.peek_name() in {"table", "matcap_ex"}:
            textures[obj.peek_name()] = obj.read().image.convert("RGB")
        elif obj.type.name == "Transform":
            transform = obj.read()
            transforms[transform.m_GameObject.path_id] = transform
            parents[obj.path_id] = transform
        elif obj.type.name == "GameObject":
            games[obj.path_id] = obj.read()

    parts = {room: [] for room in ROOMS}
    # The camera looks along the board at 45 degrees with 30 degrees of pitch.
    # Room roots include editor placements; each section is drawn in local space.
    for obj in objects:
        if obj.type.name != "SpriteRenderer":
            continue
        renderer = obj.read()
        if not renderer.m_Enabled or renderer.m_Sprite.path_id not in sprites:
            continue
        node = transforms.get(renderer.m_GameObject.path_id)
        x = y = z = 0.0
        while node and games[node.m_GameObject.path_id].m_IsActive:
            if not node.m_Father.path_id:
                room = games[node.m_GameObject.path_id].m_Name
                if room in parts:
                    name, pixels, pivot = sprites[renderer.m_Sprite.path_id]
                    if name in {"bg1", "bg2"}:
                        break  # Draw distant scenery behind the whole map, outside room bounds.
                    u, v = 208 + 16 * (x + z), 158 + 8 * (x - z)
                    left = round(u - pixels.width * pivot.x)
                    top = round(v - 19.57 * y - pixels.height * (1 - pivot.y))
                    depth = (not name.startswith("floor"), round(v, 1), renderer.m_SortingOrder, y)
                    parts[room].append((depth, pixels, left, top))
                break
            pos = node.m_LocalPosition
            x, y, z = x + pos.x, y + pos.y, z + pos.z
            node = parents.get(node.m_Father.path_id)

    for name, pixels, _ in sprites.values():
        textures[name] = pixels
    for room, pieces in parts.items():
        if not pieces:
            raise ValueError(f"Missing Tower room artwork: {room}")
        canvas = Image.new("RGBA", (432, 304))
        # The board edge supports the transparent floor tiles.
        tile_boxes = [(left, top) for depth, _, left, top in pieces if not depth[0]]
        draw = ImageDraw.Draw(canvas)
        side, top_color = (
            ("#273333", "#465657") if path.name == "type_b" else ("#856e50", "#dacbab")
        )
        if path.name.startswith("worldmap_"):
            color = textures["floor00"].resize((1, 1)).getpixel((0, 0))[:3]
            side, top_color = tuple(c // 2 for c in color), color
        for offset, fill in ((9, side), (0, top_color)):
            for left, top in tile_boxes:
                cx, cy = left + 16, top + 10 + offset
                draw.polygon(
                    [(cx - 27, cy), (cx, cy - 14), (cx + 27, cy), (cx, cy + 14)], fill=fill
                )
        for _, pixels, left, top in sorted(pieces, key=lambda piece: piece[0]):
            canvas.alpha_composite(pixels, (left, top))
        textures[room] = canvas
    return textures


def image(references, *, name, bundle="type_a"):
    assets = references.directory.parent / "resources/files/AssetBundles/Android"
    directory = "ondemand/elemental_tower" if bundle.startswith("worldmap_") else "ui/tower"
    path = assets / directory / bundle
    if not path.is_file() or not decoder_available():
        raise FileNotFoundError(
            "Tower artwork requires the installed Tower UI bundle and panel-art"
        )
    stat = path.stat()
    stamp = (stat.st_mtime_ns, stat.st_size)

    base = assets / "ui/tower/base"
    base_stat = (
        base.stat()
        if base.is_file() and name in ("room_battle", "room_boss", "room_puzzle")
        else None
    )
    mesh_stamp = (base_stat.st_mtime_ns, base_stat.st_size) if base_stat else None

    def render():
        with _lock:
            board = _board(path, stamp)
            pixels = board[MARKERS.get(name, name)]
            if mesh_stamp:
                pixels = pixels.copy()
                glow_color = None
                if bundle.startswith("worldmap_"):
                    matcap = board["matcap_ex"]
                    glow_color = matcap.resize((1, 1)).getpixel((0, 0))
                    peak = max(1, max(glow_color))
                    glow_color = tuple(round(245 * c / peak) for c in glow_color)
                piece = _pieces(base, mesh_stamp, bundle, glow_color)[name]
                pixels.alpha_composite(piece, (181, 117))
        output = BytesIO()
        pixels.save(output, format="PNG")
        return output.getvalue()

    return cached_art(path, ("tower-board-v6-horizon", name), (stamp, mesh_stamp), render)
