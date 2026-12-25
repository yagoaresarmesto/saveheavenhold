# SPDX-License-Identifier: Apache-2.0
"""Colosseum defense snapshots and independent per-preset attack formations."""

import json

from guardian_tales.core.validation import integer
from guardian_tales.teams.presets import (
    COLOSSEUM_PRESET_COUNT,
    GEAR_FIELDS,
    current_group,
    owned_party_preset,
    validate_members,
)

SET_DEFENSE_PRESET = "/colosseum/set-defense-party-preset"
SET_DEFENSE_FORMATION = "/colosseum/set-defense-party-formation"
SAVE_ATTACK_FORMATION = "/colosseum/save-formation"
PRACTICE_CONFIG = "colosseum_practice.json"
DEFAULT_POSITIONS = (12, 3, 19, 9)
FORMATION_CELLS = 20


def defense_state(account, profile):
    row = account.db.execute("SELECT value FROM colosseum_defense WHERE id=1").fetchone()
    if row:
        return json.loads(row[0]), True
    captured = profile.get("UserColosseum", {}).get("DefensePartyInfo")
    if captured and (captured.get("Preset") or {}).get("Characters") and captured.get("Formation"):
        return captured, True
    if not (account.references.directory / PRACTICE_CONFIG).is_file():
        selected = profile["User"].get("SelectedPresetId", {}).get("ColosseumAttack", 0)
        if not selected:
            return None, False
        preset = owned_party_preset(account.db, profile, selected, optional=True)
        if preset is None:
            return None, False
        return {
            "Preset": preset,
            "Formation": {"Id": 0, "Positions": list(DEFAULT_POSITIONS)},
        }, False
    config = account.references.json(PRACTICE_CONFIG)
    if (
        not isinstance(config, dict)
        or set(config) != {"preset_id"}
        or not integer(config["preset_id"], minimum=600)
        or config["preset_id"] >= 600 + COLOSSEUM_PRESET_COUNT
    ):
        raise ValueError("Configure one Colosseum attack preset ID for practice")
    preset = owned_party_preset(account.db, profile, config["preset_id"], optional=True)
    if preset is None:
        # The practice seed can refer to an attack slot the player deleted.
        return None, False
    return {"Preset": preset, "Formation": {"Id": 0, "Positions": list(DEFAULT_POSITIONS)}}, True


def valid_positions(positions, size):
    return (
        isinstance(positions, list)
        and size <= len(positions) <= len(DEFAULT_POSITIONS)
        and all(integer(position) and position <= FORMATION_CELLS for position in positions)
        and all(positions[:size])
        and len(set(positions) - {0}) == len(positions) - positions.count(0)
    )


def defense_preset(profile, value):
    # The defense editor sends a PartyPreset object. Only the roster and gear
    # references are authoritative. Other serialized properties can be derived.
    if not isinstance(value, dict) or not isinstance(value.get("Characters"), list):
        raise ValueError("Save one Colosseum defense preset")
    slots = value["Characters"]
    if len(slots) > len(DEFAULT_POSITIONS):
        raise ValueError("Save at most four Colosseum defenders")
    characters = [
        (
            {key: member[key] for key in ("Id", *GEAR_FIELDS) if key in member}
            if isinstance(member, dict)
            else member
        )
        for member in slots
        if member is not None
    ]
    validate_members(profile, characters)
    name = value.get("Name")
    if name is not None and (
        not isinstance(name, str)
        or len(name) > 64
        or any(0xD800 <= ord(character) <= 0xDFFF for character in name)
    ):
        raise ValueError("Invalid Colosseum defense name")
    return {
        "Id": value["Id"] if integer(value.get("Id")) else 0,
        "Order": value["Order"] if integer(value.get("Order")) else 0,
        "Name": name,
        "Characters": characters,
    }


def save_attack_formation(account, profile, body):
    preset_id = body["PresetId"]
    if not integer(preset_id, minimum=600) or preset_id >= 600 + COLOSSEUM_PRESET_COUNT:
        raise ValueError("Select an existing Colosseum attack preset")
    preset = owned_party_preset(account.db, profile, preset_id)
    positions = body["Positions"]
    if not valid_positions(positions, len(preset["Characters"])):
        raise ValueError("Save distinct Colosseum positions on the 20-cell grid")
    account.db.execute(
        "INSERT INTO colosseum_attack_formations VALUES(?,?) "
        "ON CONFLICT(preset_id) DO UPDATE SET positions=excluded.positions",
        (preset_id, json.dumps(positions, separators=(",", ":"))),
    )


def save_defense(account, profile, route, body):
    defense, _ = defense_state(account, profile)
    formation = defense["Formation"] if defense else {"Id": 0, "Positions": list(DEFAULT_POSITIONS)}
    if route == SET_DEFENSE_PRESET:
        preset = defense_preset(profile, body["Preset"])
        if not valid_positions(formation["Positions"], len(preset["Characters"])):
            formation = dict(formation, Positions=list(DEFAULT_POSITIONS))
    else:
        if defense is None or not valid_positions(
            body["Positions"], len(defense["Preset"]["Characters"])
        ):
            raise ValueError("Save distinct Colosseum positions on the 20-cell grid")
        preset = defense["Preset"]
        formation = dict(formation, Positions=body["Positions"])

    account.db.execute(
        "INSERT INTO colosseum_defense VALUES(1,?) "
        "ON CONFLICT(id) DO UPDATE SET value=excluded.value",
        (json.dumps({"Preset": preset, "Formation": formation}, separators=(",", ":")),),
    )


def attack_formations(account, profile):
    formations = dict(profile.get("UserColosseum", {}).get("Formations") or {})
    rows = account.db.execute(
        "SELECT preset_id, positions FROM colosseum_attack_formations"
    ).fetchall()
    if rows:
        sizes = {
            preset["Id"]: len(preset.get("Characters") or [])
            for preset in current_group(account.db, allow_fresh=True)["Presets"]
            if isinstance(preset, dict) and integer(preset.get("Id"))
        }
        for preset_id, encoded in rows:
            positions = json.loads(encoded)
            if sizes.get(preset_id) and valid_positions(positions, sizes[preset_id]):
                formations[str(preset_id)] = {"Id": preset_id, "Positions": positions}
    return formations
