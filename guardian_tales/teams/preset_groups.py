# SPDX-License-Identifier: Apache-2.0
"""Stored party preset groups, member ownership and Expedition validation."""

import json

from guardian_tales.accounts.snapshots import preserved_read

from .preset_slots import LOCAL_PARTY_BASES, integer, outside_fixed_slots, roster_limit

GEAR_FIELDS = ("Weapon1", "Weapon2", "Accessory", "Orb1", "Orb2", "Merch", "Relic")


def create_tables(db):
    db.execute(
        "CREATE TABLE IF NOT EXISTS character_list_preset_state (id INTEGER PRIMARY KEY CHECK(id=1), value TEXT NOT NULL)"
    )
    db.execute(
        "CREATE TABLE IF NOT EXISTS preset_selection_requests "
        "(operation_id TEXT PRIMARY KEY, request TEXT NOT NULL)"
    )
    db.execute(
        "CREATE TABLE IF NOT EXISTS party_preset_state "
        "(id INTEGER PRIMARY KEY CHECK(id=1), value TEXT NOT NULL)"
    )
    db.execute(
        "CREATE TABLE IF NOT EXISTS preset_edit_requests "
        "(operation_id TEXT PRIMARY KEY, request TEXT NOT NULL)"
    )
    db.execute(
        "CREATE TABLE IF NOT EXISTS preset_delete_requests "
        "(operation_id TEXT PRIMARY KEY, request TEXT NOT NULL)"
    )
    db.execute(
        "CREATE TABLE IF NOT EXISTS preset_reorder_requests "
        "(operation_id TEXT PRIMARY KEY, request TEXT NOT NULL)"
    )


def current_group(db, character_list=False, *, allow_fresh=False):
    if character_list:
        from guardian_tales.modes.tetis.tetis_presets import group

        return group(db)
    captured = preserved_read(db, "/preset/get-presets")
    group = captured.get("UserPartyPreset2") if isinstance(captured, dict) else None
    if captured is None and allow_fresh:
        row = db.execute("SELECT value FROM party_preset_state WHERE id=1").fetchone()
        group = json.loads(row[0]) if row else {"Cas": 0, "Presets": []}
    presets = group.get("Presets") if isinstance(group, dict) else None
    if not isinstance(presets, list):
        raise ValueError("Captured party presets are required")
    return group


def validate_members(profile, characters, allow_empty=False, limit=4):
    if not isinstance(characters, list) or not int(not allow_empty) <= len(characters) <= limit:
        raise ValueError("Saved preset has an invalid number of characters")
    user = profile["User"]
    owned = {row["Id"] for row in user["Characters"]}
    equipment = {row["Id"] for kind in ("ItemWeapons", "ItemMiscs") for row in user[kind]}
    selected = set()
    for character in characters:
        if (
            not isinstance(character, dict)
            or not integer(character.get("Id"), 1)
            or character["Id"] not in owned
            or character["Id"] in selected
        ):
            raise ValueError("Saved preset references an invalid or repeated owned character")
        selected.add(character["Id"])
        for field in GEAR_FIELDS:
            item = character.get(field)
            if item is not None and (not integer(item) or item and item not in equipment):
                raise ValueError("Saved preset references unowned equipment")


def owned_party_preset(db, profile, preset_id, character_list=False, *, optional=False):
    base = preset_id // 100 * 100
    local = base in LOCAL_PARTY_BASES and not outside_fixed_slots(base, preset_id)
    group = current_group(db, character_list, allow_fresh=local)
    matches = [p for p in group["Presets"] if isinstance(p, dict) and p.get("Id") == preset_id]
    if optional and (not matches or len(matches) == 1 and matches[0].get("Characters") == []):
        return None
    if len(matches) != 1 or not integer(matches[0]["Id"], 1):
        raise ValueError("Saved party preset is missing or ambiguous")
    validate_members(profile, matches[0].get("Characters"), limit=roster_limit(base))
    return matches[0]


def validate_expedition_preset(db, profile, preset_id):
    captured = preserved_read(db, "/preset/get-presets") or {}
    group = captured.get("UserMultiPartyPreset")
    rows = group.get("Presets") if isinstance(group, dict) else None
    if not isinstance(rows, list):
        raise ValueError("Captured Expedition presets are required")
    presets = [row for row in rows if isinstance(row, dict) and row.get("Id") == preset_id]
    parties = presets[0].get("Parties") if len(presets) == 1 else None
    if (
        not isinstance(parties, list)
        or len(parties) != 3
        or not all(isinstance(party, dict) for party in parties)
    ):
        raise ValueError("Select a saved three-party Expedition preset")
    for index, party in enumerate(parties):
        validate_members(profile, party.get("Characters"), allow_empty=index > 0)


def write_group(db, group, character_list=False):
    table = "character_list_preset_state" if character_list else "party_preset_state"
    db.execute(
        f"INSERT INTO {table} VALUES(1,?) ON CONFLICT(id) DO UPDATE SET value=excluded.value",
        (json.dumps(group, separators=(",", ":")),),
    )
