# SPDX-License-Identifier: Apache-2.0
"""Preserved Kama-ZONE floor catalogs and deterministic encounter generation."""

import math
import random
from functools import lru_cache

from guardian_tales.core.validation import integer

from . import (
    kamazone,
    kamazone_loot,
)

HP_SCALE = 10000
COMBAT = ("Normal", "Elite", "Boss")
NODE_TYPES = ("Starting", *COMBAT, "Shelter", "Shop", "Special")
ENTRY_TYPES = (*COMBAT, "Shelter", "Shop", "Special")
PROBABILITIES = ("Normal", "Elite", "Shelter", "Shop", "Special")


@lru_cache(maxsize=2)
def catalog(source, season_id, floor=1):
    if not kamazone.playable_season(source, season_id):
        raise ValueError("Kama-ZONE challenge requires a preserved Global season")
    mode = kamazone.mode_data(source, season_id)
    season = kamazone.one(mode["Seasons"], "Id", season_id)
    maximum = season.get("MaxDifficulty")
    if not integer(maximum, maximum=32, minimum=1):
        raise ValueError("Invalid Kama-ZONE season difficulty range")
    layouts = season.get("Floors", [1])
    if not isinstance(layouts, list) or not layouts or not integer(floor, minimum=1):
        raise ValueError("Missing seasonal Kama-ZONE floor layout")
    # The last authored layout repeats for infinity. The native client computes
    # enemy levels via GetInfiniteLevel and uses floor 8 for reward lookups.
    last_regular = max(row["Floor"] for row in mode["Difficulty"])
    if floor > last_regular and len(layouts) <= last_regular:
        raise ValueError("This season has no infinity floor layout")
    regular = min(floor, last_regular)
    tiers = {}
    for difficulty in range(1, maximum + 1):
        rows = [
            r
            for r in mode.get("Difficulty", [])
            if isinstance(r, dict)
            and r.get("Difficulty") == difficulty
            and r.get("Floor") == regular
        ]
        if len(rows) != 1 or any(
            not integer(rows[0].get(k), minimum=1)
            for k in ("NormalLevel", "EliteLevel", "BossLevel")
        ):
            raise ValueError("Missing or ambiguous Kama-ZONE difficulty/floor definitions")
        tiers[difficulty] = rows[0]
    floors = [
        r
        for r in mode.get("FloorPresets", [])
        if isinstance(r, dict) and r.get("FloorId") == layouts[min(floor, len(layouts)) - 1]
    ]
    if not 2 <= len(floors) <= 128 or any(
        not integer(r.get("Id"), minimum=1) or not integer(r.get("Step")) for r in floors
    ):
        raise ValueError("Invalid opening Kama-ZONE floor graph")
    nodes = {r["Id"]: r for r in floors}
    roots = [r["Id"] for r in floors if r["Step"] == 0]
    if len(nodes) != len(floors) or len(roots) != 1:
        raise ValueError("Kama-ZONE floor requires one starting node and unique IDs")
    for row in floors:
        next_ids = row.get("NextNodeIds")
        if next_ids is not None and (
            not isinstance(next_ids, list)
            or not next_ids
            or len(set(next_ids)) != len(next_ids)
            or any(
                not integer(i, minimum=1) or i not in nodes or nodes[i]["Step"] != row["Step"] + 1
                for i in next_ids
            )
        ):
            raise ValueError("Invalid Kama-ZONE floor connections")
        if row["Id"] != roots[0] and next_ids:
            weights = [row.get(k + "Prob") for k in PROBABILITIES]
            if (
                any(type(w) not in (int, float) or not math.isfinite(w) or w < 0 for w in weights)
                or sum(weights) <= 0
            ):
                raise ValueError("Invalid Kama-ZONE node probabilities")
    monsters = mode.get("Monsters")
    presets = mode.get("BattlePresets")
    if not isinstance(monsters, list) or not isinstance(presets, list):
        raise ValueError("Kama-ZONE battle definitions are missing")
    monsters = [
        r
        for r in monsters
        if isinstance(r, dict)
        and r.get("Hidden") is False
        and integer(r.get("Id"), minimum=1)
        and integer(r.get("MonsterId"), minimum=1)
    ]
    groups = {kind: {} for kind in COMBAT}
    for row in presets:
        if (
            not isinstance(row, dict)
            or row.get("Hidden") is not False
            or row.get("Difficulty") not in groups
        ):
            continue
        if not integer(row.get("GroupId"), minimum=1) or not integer(
            row.get("Position"), maximum=24
        ):
            raise ValueError("Invalid Kama-ZONE battle preset identity/position")
        explicit, classes = row.get("Monster"), row.get("Class")
        candidates = (
            [r["Id"] for r in monsters if r["Id"] == explicit]
            if explicit is not None
            else [
                r["Id"] for r in monsters if isinstance(classes, list) and r.get("Class") in classes
            ]
        )
        groups[row["Difficulty"]].setdefault(row["GroupId"], []).append(
            (row["Position"], candidates)
        )
    for kind, by_id in groups.items():
        groups[kind] = {
            ident: rows
            for ident, rows in by_id.items()
            if rows and len({r[0] for r in rows}) == len(rows) and all(r[1] for r in rows)
        }
        if not groups[kind]:
            raise ValueError("No usable preserved Kama-ZONE " + kind + " battle preset")
    next_tiers = {
        row["Difficulty"]
        for row in mode["Difficulty"]
        if floor < len(layouts) and row.get("Floor") == floor + 1
    }
    return dict(
        tiers=tiers,
        nodes=nodes,
        starting=roots[0],
        groups=groups,
        next_tiers=next_tiers,
        infinity_floor=last_regular if len(layouts) > last_regular else None,
        loot=kamazone_loot.pools(mode, season, COMBAT),
    )


@lru_cache(maxsize=4)
def floor_nodes(source, season_id, seed, floor=1):
    data = catalog(source, season_id, floor)
    rng = random.Random(seed if floor == 1 else f"kamazone-floor:{seed}:{floor}")
    kinds = {}
    for ident, row in sorted(data["nodes"].items()):
        kinds[ident] = (
            "Starting"
            if ident == data["starting"]
            else (
                "Boss"
                if not row.get("NextNodeIds")
                else rng.choices(PROBABILITIES, [row[k + "Prob"] for k in PROBABILITIES])[0]
            )
        )
    # Keep a reachable opening battle for this local entry milestone, choosing
    # only a type with nonzero probability in the original floor definition.
    opening = data["nodes"][data["starting"]].get("NextNodeIds") or []
    if not any(kinds[i] in COMBAT for i in opening):
        first = next((i for i in opening if data["nodes"][i].get("NormalProb", 0) > 0), None)
        if first is None:
            raise ValueError("Opening Kama-ZONE floor has no reachable normal battle")
        kinds[first] = "Normal"
    result = []
    for ident, row in sorted(data["nodes"].items()):
        kind = kinds[ident]
        enemies = []
        if kind in COMBAT:
            groups = data["groups"][kind]
            group = groups[rng.choice(sorted(groups))]
            enemies = [
                dict(Id=rng.choice(ids), Position=position, OptionId=None, Hp=HP_SCALE)
                for position, ids in group
            ]
        result.append(
            dict(
                Id=ident,
                Step=row["Step"],
                Type=kind,
                State=0,
                BattleMonsters=enemies,
                LootArtifacts=[],
                LootCurses=[],
                ShopArtifacts={},
                ShopCurses={},
                ShopEffectArtifacts={},
                SpecialEventChoices={},
                ChoiceEffectResults=[],
            )
        )
    return result
