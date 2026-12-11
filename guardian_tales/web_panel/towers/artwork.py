# SPDX-License-Identifier: Apache-2.0
"""Compose the normal Tower's board and markers from its installed native sprites."""

from functools import lru_cache
from io import BytesIO
from threading import Lock

from guardian_tales.panel_common.art_cache import cached_art
from guardian_tales.panel_common.artwork import decoder_available

MARKERS = {
    "boss": "type_boss",
    "battle": "type_battle",
    "puzzle": "type_puzzle",
    "run": "gate00",
    "battlepuzzle": "type_puzzle",
    "stage": "type_base",
}
IMAGES = ("hall", *MARKERS)
_lock = Lock()


@lru_cache(maxsize=2)
def _sprites(path, stamp):
    import UnityPy

    names = set(MARKERS.values()) | {"floor00", "floor01", "floor02", "piller01", "chest"}
    return {
        obj.peek_name(): obj.read().image.convert("RGBA")
        for obj in UnityPy.load(str(path)).objects
        if obj.type.name == "Sprite" and obj.peek_name() in names
    }


def _hall(sprites):
    from PIL import Image

    canvas = Image.new("RGBA", (244, 205))
    props = {
        (0, 0): "gate00",
        (0, 3): "piller01",
        (4, 0): "piller01",
        (5, 1): "type_boss",
        (1, 4): "type_battle",
        (4, 5): "chest",
    }
    cells = sorted(((c, r) for c in range(7) for r in range(6)), key=sum)
    for layer in ("tiles", "props"):
        for col, row in cells:
            if layer == "tiles":
                name = ("floor00", "floor01", "floor02")[(col + row * 2) % 3]
            else:
                name = props.get((col, row))
                if not name:
                    continue
            sprite = sprites[name]
            x = 113 + (col - row) * 16
            y = 93 + (col + row) * 8 + (10 if layer == "tiles" else 0)
            canvas.alpha_composite(sprite, (x - sprite.width // 2, y - sprite.height))
    return canvas.crop(canvas.getbbox())


def image(references, *, name):
    path = references.directory.parent / "resources/files/AssetBundles/Android/ui/tower/type_a"
    if not path.is_file() or not decoder_available():
        raise FileNotFoundError(
            "Tower artwork requires the installed Tower UI bundle and panel-art"
        )
    stat = path.stat()
    stamp = (stat.st_mtime_ns, stat.st_size)

    def render():
        with _lock:
            sprites = _sprites(path, stamp)
        pixels = _hall(sprites) if name == "hall" else sprites[MARKERS[name]]
        output = BytesIO()
        pixels.save(output, format="PNG")
        return output.getvalue()

    return cached_art(path, ("normal-tower-v1", name), stamp, render)
