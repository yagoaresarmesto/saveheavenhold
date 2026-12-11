# SPDX-License-Identifier: Apache-2.0
"""Compose the excavation panorama from sprites installed with the guild event."""

from io import BytesIO

from guardian_tales.panel_common.art_cache import cached_art
from guardian_tales.panel_common.artwork import decoder_available


def landscape(references):
    path = (
        references.directory.parent
        / "resources/files/AssetBundles/Android/ondemand/guildmeteor/background"
    )
    if not decoder_available() or not path.is_file():
        raise FileNotFoundError("The installed Meteor Excavation artwork is unavailable")
    stat = path.stat()
    return cached_art(
        path, "meteor-panorama-v1", (stat.st_mtime_ns, stat.st_size), lambda: _render(path)
    )


def _render(path):
    import UnityPy
    from PIL import Image

    names = {"meteo_stage_sky", "meteo_stage_bg", "m05_full", "select_drone_body"}
    sprites = {
        obj.peek_name(): obj.read().image.convert("RGBA")
        for obj in UnityPy.load(path.read_bytes()).objects
        if obj.type.name == "Sprite" and obj.peek_name() in names
    }
    scene = Image.new("RGBA", (880, 400), "#7bc9e2")
    scene.alpha_composite(sprites["meteo_stage_sky"])
    scene.alpha_composite(sprites["meteo_stage_bg"], (0, 56))
    scene.alpha_composite(sprites["m05_full"], (333, 93))
    drone = sprites["select_drone_body"].resize((135, 84), Image.Resampling.LANCZOS)
    scene.alpha_composite(drone, (605, 48))
    stream = BytesIO()
    scene.convert("RGB").save(stream, format="WEBP", quality=90)
    return stream.getvalue()
