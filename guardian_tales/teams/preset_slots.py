# SPDX-License-Identifier: Apache-2.0
"""Party preset slot limits, roster sizes and creation order by mode."""

import json

from guardian_tales.content.static_tables import source_tables

SELECTION_FIELDS = {
    100: "Rift",
    300: "EventRift",
    400: "InfiniteTower",
    500: "Tower",
    600: "ColosseumAttack",
    700: "GuildRaidAndConquest",
    800: "SingleRaid",
    1000: "Arena",
    1100: "DeathMatch",
    1300: "GuildPunchKing",
    1600: "ScareCrow",
    1700: "RogueChess",
    1900: "UnexploredExpedition",
}
# Fixed slots use PresetCountS3[mode - 1].
RIFT_PRESET_COUNT = 2
EVENT_RIFT_PRESET_COUNT = 1
ORBITAL_PRESET_TYPE = 4
STOCK_ORBITAL_PRESET_COUNT = 5
ORBITAL_PRESET_COUNT = 15
TOWER_PRESET_COUNT = 6
COLOSSEUM_PRESET_COUNT = 30
RAID_PRESET_COUNT = 30
SINGLE_RAID_PRESET_COUNT = 10
ARENA_PRESET_COUNT = 4
DEATH_MATCH_PRESET_COUNT = 4
DKA_PRESET_COUNT = 7
SCARECROW_PRESET_COUNT = 6
EXPEDITION_PRESET_COUNT = 20
TETIS_PRESET_COUNT = 15
UNEXPLORED_PRESET_COUNT = 4
TETIS_ROSTER_SIZE = 8
FIXED_CREATION_COUNTS = {
    100: RIFT_PRESET_COUNT,
    300: EVENT_RIFT_PRESET_COUNT,
    500: TOWER_PRESET_COUNT,
    600: COLOSSEUM_PRESET_COUNT,
    700: RAID_PRESET_COUNT,
    800: SINGLE_RAID_PRESET_COUNT,
    1000: ARENA_PRESET_COUNT,
    1100: DEATH_MATCH_PRESET_COUNT,
    1300: DKA_PRESET_COUNT,
    1600: SCARECROW_PRESET_COUNT,
    1700: TETIS_PRESET_COUNT,
    1900: UNEXPLORED_PRESET_COUNT,
}
LOCAL_PARTY_BASES = (100, 300, 500, 600, 800, 1000, 1100, 1600, 1900)


def roster_limit(base):
    if base == 1700:
        return TETIS_ROSTER_SIZE
    return 3 if base in (1000, 1100, 1900) else 4


def editable_slot(base, preset_id, character_list):
    return (
        base in SELECTION_FIELDS
        and character_list == (base == 1700)
        and not outside_fixed_slots(base, preset_id)
    )


def outside_fixed_slots(base, preset_id):
    # Orbital and Raid may already have saved teams beyond their creation limits.
    return (
        base in FIXED_CREATION_COUNTS
        and base != 700
        and preset_id >= base + FIXED_CREATION_COUNTS[base]
    )


def integer(value, minimum=0):
    return type(value) is int and minimum <= value <= 0x7FFFFFFF


def local_orbital_slot_count(constants):
    counts = constants.get("PresetCountS3") if isinstance(constants, dict) else None
    if isinstance(counts, list) and len(counts) >= ORBITAL_PRESET_TYPE:
        stock = counts[ORBITAL_PRESET_TYPE - 1]
        if type(stock) is int and stock in (STOCK_ORBITAL_PRESET_COUNT, ORBITAL_PRESET_COUNT):
            return ORBITAL_PRESET_COUNT
    return None


def orbital_slot_count(references, *, fallback=None):
    source = references.directory / "static_data_get.bin"
    if source.is_file():
        try:
            constants = source_tables(references.read_bytes(source.name)).get("constants")
            if constants is not None:
                count = local_orbital_slot_count(json.loads(constants[1]))
                if count is not None:
                    return count
        except ValueError:
            # Older setups may only have the small derived preset catalog.
            pass
    path = references.directory / "orbital_preset_catalog.json"
    if not path.is_file():
        if fallback is not None:
            return fallback
        raise ValueError("Creating an Orbital preset requires a matching external catalog")
    if path.stat().st_size > 4096:
        raise ValueError("Invalid Orbital preset catalog")
    catalog = references.json(path.name)
    if (
        not isinstance(catalog, dict)
        or set(catalog) != {"client", "count"}
        or catalog["client"] != references.client
        or not integer(catalog["count"], 1)
        or catalog["count"] > 100
    ):
        raise ValueError("Invalid Orbital preset catalog")
    return catalog["count"]


def new_definition(references, group, incoming, base):
    count = orbital_slot_count(references) if base == 400 else FIXED_CREATION_COUNTS[base]
    # The native list builds missing slots from the mode's base ID and uses
    # Order=999 for an unsaved definition. Existing teams keep their order.
    if (
        not base <= incoming["Id"] < base + count
        or type(incoming["Order"]) is not int
        or incoming["Order"] != 999
    ):
        raise ValueError("Create an unused configured party slot with native empty order")
    teams = [
        row
        for row in group["Presets"]
        if isinstance(row, dict) and integer(row.get("Id")) and base <= row["Id"] < base + 100
    ]
    if (
        len(teams) >= count
        or len({row["Id"] for row in teams}) != len(teams)
        or any(
            not base <= row["Id"] < base + count
            or not integer(row.get("Order"))
            or row["Order"] >= 999
            for row in teams
        )
    ):
        raise ValueError("Invalid saved slot count or order for this preset mode")
    order = max((row["Order"] for row in teams), default=-1) + 1
    if order >= 999:
        raise ValueError("No supported order remains for a new party preset")
    return {"Id": incoming["Id"], "Order": order}
