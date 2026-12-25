# SPDX-License-Identifier: Apache-2.0
"""Immutable Guild War stage and castle catalogs keyed by compressed content."""

import json
from functools import lru_cache

from guardian_tales.content.static_tables import decode, records


@lru_cache(maxsize=2)
def cooperative_stage_ids(body, season_id):
    _, items = records(decode(body))
    war = json.loads(items["guildwar"][1])
    seasons = war.get("Seasons") if isinstance(war, dict) else None
    sets = war.get("CastleStageSet") if isinstance(war, dict) else None
    if (
        not isinstance(seasons, list)
        or len(seasons) != 1
        or not isinstance(seasons[0], dict)
        or seasons[0].get("Id") != season_id
        or type(seasons[0].get("CastleStageGroupId")) is not int
        or not isinstance(sets, list)
        or any(not isinstance(row, dict) for row in sets)
    ):
        raise ValueError("Invalid Guild War season stage group")
    matches = [
        row
        for row in sets
        if row.get("StageSetType") == "Coop"
        and row.get("GroupId") == seasons[0]["CastleStageGroupId"]
    ]
    if len(matches) != 1:
        raise ValueError("Expected one native cooperative Guild War stage set")
    stages = []
    for key in ("SiegeStageIds", "DefenceStageIds"):
        values = matches[0].get(key)
        if not isinstance(values, list) or any(type(v) is not int or v <= 0 for v in values):
            raise ValueError("Invalid cooperative Guild War stage list")
        stages.extend(values)
    if not stages or len(set(stages)) != len(stages):
        raise ValueError("Missing or ambiguous cooperative Guild War stages")
    return frozenset(stages)


@lru_cache(maxsize=2)
def offense_stage_ids(body, season_id, castle_id):
    castles = {row[0]: row for row in castle_rows(body, season_id)}
    if castle_id and castle_id not in castles:
        raise ValueError("The selected siege target is missing from the native deployment")
    grades = {castles[castle_id][2]} if castle_id else {row[2] for row in castles.values()}
    _, items = records(decode(body))
    war = json.loads(items["guildwar"][1])
    group = war["Seasons"][0].get("CastleStageGroupId")
    rows = war.get("CastleStageSet")
    if type(group) is not int or group <= 0 or not isinstance(rows, list):
        raise ValueError("Invalid Guild War siege stage group")
    if any(not isinstance(row, dict) for row in rows):
        raise ValueError("Invalid Guild War stage set")
    stages = set()
    for grade in sorted(grades):
        matches = [
            row
            for row in rows
            if row.get("GroupId") == group and row.get("StageSetType") == f"MultiGrade{grade}"
        ]
        if len(matches) != 1:
            raise ValueError("Expected one native siege stage set per deployed castle grade")
        values = matches[0].get("SiegeStageIds")
        if (
            not isinstance(values, list)
            or not values
            or any(type(value) is not int or not 0 < value <= 0x7FFFFFFF for value in values)
            or len(set(values)) != len(values)
            or stages.intersection(values)
        ):
            raise ValueError("Invalid or ambiguous native castle siege stages")
        stages.update(values)
    return frozenset(stages)


@lru_cache(maxsize=2)
def defense_stage_ids(body, season_id, castle_id):
    castles = {row[0]: row for row in castle_rows(body, season_id)}
    if castle_id not in castles:
        raise ValueError("The selected defense castle is missing from the native deployment")
    _, items = records(decode(body))
    war = json.loads(items["guildwar"][1])
    group = war["Seasons"][0].get("CastleStageGroupId")
    rows = war.get("CastleStageSet")
    if type(group) is not int or group <= 0 or not isinstance(rows, list):
        raise ValueError("Invalid Guild War defense stage group")
    if any(not isinstance(row, dict) for row in rows):
        raise ValueError("Invalid Guild War stage set")
    matches = [
        row
        for row in rows
        if row.get("GroupId") == group
        and row.get("StageSetType") == f"MultiGrade{castles[castle_id][2]}"
    ]
    if len(matches) != 1:
        raise ValueError("Expected one matching native castle-grade defense set")
    stages = matches[0].get("DefenceStageIds")
    if (
        not isinstance(stages, list)
        or not stages
        or any(type(value) is not int or not 0 < value <= 0x7FFFFFFF for value in stages)
        or len(set(stages)) != len(stages)
    ):
        raise ValueError("Invalid native castle defense stages")
    return frozenset(stages)


@lru_cache(maxsize=2)
def castle_rows(body, season_id):
    # The caller verifies the prepared file before looking up its cached rows.
    # Immutable cache rows prevent callers from altering subsequent responses.
    _, items = records(decode(body))
    war = json.loads(items["guildwar"][1])
    seasons = war.get("Seasons") if isinstance(war, dict) else None
    if (
        not isinstance(seasons, list)
        or len(seasons) != 1
        or not isinstance(seasons[0], dict)
        or seasons[0].get("Id") != season_id
        or type(seasons[0].get("CastleDeployGroupId")) is not int
        or seasons[0]["CastleDeployGroupId"] <= 0
    ):
        raise ValueError("Invalid Guild War castle deployment group")
    group = seasons[0]["CastleDeployGroupId"]
    specs, spots = war.get("CastleSpecs"), war.get("CastleDeploySpots")
    if not isinstance(specs, list) or not isinstance(spots, list):
        raise ValueError("Missing native Guild War castle deployment")
    spot_ids = []
    for spot in spots:
        if not isinstance(spot, dict) or type(spot.get("SpotId")) is not int or spot["SpotId"] <= 0:
            raise ValueError("Invalid Guild War castle spot")
        spot_ids.append(spot["SpotId"])
    if len(set(spot_ids)) != len(spot_ids):
        raise ValueError("Ambiguous Guild War castle spots")
    selected, used_spots = {}, set()
    for row in specs:
        if not isinstance(row, dict) or type(row.get("GroupId")) is not int:
            raise ValueError("Invalid Guild War castle specification")
        if row["GroupId"] != group:
            continue
        if (
            type(row.get("Id")) is not int
            or not 0 < row["Id"] <= 0x7FFFFFFF
            or row["Id"] in selected
            or type(row.get("Grade")) is not int
            or row["Grade"] not in (1, 2, 3, 4)
            or type(row.get("SpotId")) is not int
            or row["SpotId"] not in spot_ids
            or row["SpotId"] in used_spots
        ):
            raise ValueError("Invalid or ambiguous Guild War castle deployment")
        selected[row["Id"]] = row
        used_spots.add(row["SpotId"])
    if not selected:
        raise ValueError("The enabled Guild War season has no native castles")
    return tuple(
        (row["Id"], row["GroupId"], row["Grade"], row["SpotId"]) for row in selected.values()
    )
