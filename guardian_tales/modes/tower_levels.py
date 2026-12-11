# SPDX-License-Identifier: Apache-2.0
"""Per-floor enemy levels for the installed Towers, applied to the Global static response."""

import json
from functools import lru_cache

from guardian_tales.content.stage_levels import pack_stage_levels
from guardian_tales.modes.guild.punchking_static import atomic_write
from guardian_tales.modes.guild.raid_static import decode, records, source_tables
from guardian_tales.modes.solo_dungeons import available, region
from guardian_tales.runtime.state_lock import StateLock
from guardian_tales.settlement.village import integer

MAX_LEVEL = 180
NORMAL_TOWER = 20201
HEAVENHOLD_TOWER = 20202
HORIZON_TOWERS = {
    "light": 23001,
    "basic": 23002,
    "fire": 23003,
    "water": 23004,
    "earth": 23005,
    "dark": 23006,
}
# Published hero chapters, display names, map themes and character atlas frames.
HERO_TOWERS = {
    29003: ("AA72", "ice", "summer_android_3"),
    29001: ("Eunha", "none", "dokkaebi_3"),
    29004: ("Callie", "dark", "wrestler_3"),
    29007: ("Arabelle", "dark", "villain_redhood_3"),
    29005: ("Kamael", "earth", "kamael_3"),
    29006: ("J", "ice", "mermaid_spy_3"),
}
FLOOR_LIMITS = {NORMAL_TOWER: 50, HEAVENHOLD_TOWER: 90}
# Keep the original file and lock so the floor-50 CLI and web panel share one revision.
SELECTION = "tower_floor_50_trial.json"


class LevelChanged(ValueError):
    pass


def selection(refs):
    if not (refs.directory / SELECTION).exists():
        return (), 0
    data = refs.json(SELECTION)
    if not isinstance(data, dict) or not integer(data.get("revision"), minimum=1):
        raise ValueError("Invalid Tower settings revision")
    if set(data) == {"revision", "enabled"} and type(data["enabled"]) is bool:
        return (((202010050, 130),) if data["enabled"] else ()), data["revision"]
    overrides = data.get("levels")
    if not isinstance(overrides, dict) or any(
        not key.isascii()
        or not key.isdecimal()
        or str(int(key)) != key
        or not integer(value, MAX_LEVEL, 1)
        for key, value in overrides.items()
    ):
        raise ValueError("Invalid Tower floor levels")
    return tuple(sorted((int(k), v) for k, v in overrides.items())), data["revision"]


@lru_cache(maxsize=2)
def catalog(body):
    tables = source_tables(body)
    if not {"stages", "__checksum__"} <= tables.keys():
        raise ValueError("Missing Tower stage tables")
    floors = _floors(json.loads(tables["stages"][1]), tables)
    items = (
        {item["Id"]: item for item in json.loads(tables["items"][1])} if "items" in tables else {}
    )
    for floor in floors.values():
        for reward in floor["rewards"]:
            item = items.get(reward["id"], {})
            sprite = item.get("SpriteName") or {}
            reward["sprite"] = sprite.get("default")
            reward["itemType"] = item.get("Type")
            name = item.get("Name") or f"Item {reward['id']}"
            reward["name"] = name.replace("_", " ").title()
    return floors


def _floors(stages, tables):
    limits = FLOOR_LIMITS.copy()
    if "tower2" in tables:
        tower_table = json.loads(tables["tower2"][1])
        for entry in tower_table.get("HeroTowers", []):
            tower = 29000 + entry["ChapterId"]
            limit = region(entry.get("TotalFloor"))
            if tower in HERO_TOWERS and available(entry) and integer(limit, minimum=1):
                limits[tower] = limit
        for entry in tower_table.get("ElementalTowers", []):
            tower = 23000 + entry["ChapterId"]
            limit = region(entry.get("TotalFloors"))
            if tower in HORIZON_TOWERS.values() and integer(limit, minimum=1):
                limits[tower] = limit
    result = {}
    for row in stages:
        ident = row["Id"]
        tower = ident // 10000
        if tower not in limits or "Tower" not in (row.get("Event") or []):
            continue
        floor = row["StageNo"]
        if not integer(floor, limits[tower], 1) or ident != tower * 10000 + floor:
            continue
        original = region(row.get("StandardLevel"))
        if (
            ident in result
            or not isinstance(row.get("StandardLevel"), dict)
            or not integer(original)
        ):
            raise ValueError("Invalid original Tower floor level")
        tile = (region(row.get("Tilemap")) or "").split("_")
        kind_index = 2 if tower in HORIZON_TOWERS.values() else 1
        if tower in HERO_TOWERS:
            kind_index = 3
        kind = tile[kind_index] if len(tile) > kind_index and tile[0] == "tower" else "stage"
        rewards = region(row.get("Rewards"))
        drops = [
            {"id": entry["ItemId"], "amount": entry["Amount"]}
            for entry in (rewards or [])
            if isinstance(entry, dict)
            and integer(entry.get("ItemId"), minimum=1)
            and integer(entry.get("Amount"), minimum=1)
        ]
        result[ident] = dict(
            id=ident,
            floor=floor,
            original=original + 1,
            kind=kind,
            rewardAmount=drops[0]["amount"] if drops else None,
            rewards=drops,
        )
    if not result:
        raise ValueError("Tower floors are missing from the installed catalog")
    return result


@lru_cache(maxsize=2)
def prepare(body, levels, revision):
    overrides = dict(levels)
    lines, tables = records(decode(body))
    content = tables["stages"][1]
    if overrides:
        stages = json.loads(content)
        if not overrides.keys() <= _floors(stages, tables).keys():
            raise ValueError("Unknown Tower floor in saved settings")
        for row in stages:
            if row["Id"] in overrides:
                row["StandardLevel"]["KakaoGlobal"] = overrides[row["Id"]] - 1
        content = json.dumps(stages, ensure_ascii=False, separators=(",", ":"))
    return pack_stage_levels(lines, tables, content, revision, b"local-tower-floor-50-v1")


def _tower_floors(source, tower):
    floors = {key: row for key, row in catalog(source).items() if key // 10000 == tower}
    if not floors:
        raise ValueError("The selected tower is missing from the installed catalog")
    return floors


def state(refs, *, tower=NORMAL_TOWER):
    pairs, revision = selection(refs)
    overrides = dict(pairs)
    source = refs.read_bytes("static_data_get.bin")
    floors = _tower_floors(source, tower)
    installed = {key // 10000 for key in catalog(source)}
    return {
        "heroTowers": [
            dict(id=ident, name=name, theme=theme, sprite=sprite)
            for ident, (name, theme, sprite) in HERO_TOWERS.items()
            if ident in installed
        ],
        "floors": [
            dict(row, level=overrides.get(key, row["original"]), custom=key in overrides)
            for key, row in sorted(floors.items())
        ],
        "revision": revision,
        "maxLevel": MAX_LEVEL,
    }


def set_level(refs, stage, level, *, tower=NORMAL_TOWER, expected_revision=None):
    with StateLock(refs.directory, filename=".tower_floor_50.lock"):
        pairs, revision = selection(refs)
        if expected_revision is not None and revision != expected_revision:
            raise LevelChanged("Tower levels changed. Review the current floor and try again.")
        source = refs.read_bytes("static_data_get.bin")
        floors = _tower_floors(source, tower)
        if stage != "all" and (not integer(stage, minimum=1) or stage not in floors):
            raise ValueError("Choose a floor from the selected tower")
        if level is not None and not integer(level, MAX_LEVEL, 1):
            raise ValueError("Choose an enemy level from 1 to 180")
        overrides = dict(pairs)
        for target in floors if stage == "all" else (stage,):
            if level is None or level == floors[target]["original"]:
                overrides.pop(target, None)
            else:
                overrides[target] = level
        updated = tuple(sorted(overrides.items()))
        if updated != pairs:
            revision += 1
            prepare(source, updated, revision)
            atomic_write(
                refs.directory / SELECTION,
                json.dumps({"revision": revision, "levels": overrides}).encode(),
            )
        return revision


def apply(refs, body, *, tower=NORMAL_TOWER):
    if not isinstance(body, dict) or not integer(body.get("revision")):
        raise ValueError("Reload Towers before editing")
    if body.keys() == {"stage", "level", "revision"} and integer(body["level"], MAX_LEVEL, 1):
        level = body["level"]
    elif body.keys() == {"stage", "restore", "revision"} and body["restore"] is True:
        level = None
    else:
        raise ValueError("Choose a level from 1 to 180 or restore the original level")
    set_level(refs, body["stage"], level, tower=tower, expected_revision=body["revision"])
