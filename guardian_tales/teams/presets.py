# SPDX-License-Identifier: Apache-2.0
"""Save party presets and manage per-mode team selections."""

import json

from guardian_tales.core.limits import MAX_REVISION
from guardian_tales.modes.expedition.expedition import enabled as expedition_enabled

from .preset_groups import (
    GEAR_FIELDS,
    current_group,
    owned_party_preset,
    validate_expedition_preset,
    validate_members,
    write_group,
)
from .preset_groups import create_tables as create_tables
from .preset_slots import ARENA_PRESET_COUNT as ARENA_PRESET_COUNT
from .preset_slots import COLOSSEUM_PRESET_COUNT as COLOSSEUM_PRESET_COUNT
from .preset_slots import DEATH_MATCH_PRESET_COUNT as DEATH_MATCH_PRESET_COUNT
from .preset_slots import DKA_PRESET_COUNT as DKA_PRESET_COUNT
from .preset_slots import EVENT_RIFT_PRESET_COUNT as EVENT_RIFT_PRESET_COUNT
from .preset_slots import (
    EXPEDITION_PRESET_COUNT,
    LOCAL_PARTY_BASES,
    SELECTION_FIELDS,
    editable_slot,
    integer,
    new_definition,
    outside_fixed_slots,
    roster_limit,
)
from .preset_slots import FIXED_CREATION_COUNTS as FIXED_CREATION_COUNTS
from .preset_slots import ORBITAL_PRESET_COUNT as ORBITAL_PRESET_COUNT
from .preset_slots import ORBITAL_PRESET_TYPE as ORBITAL_PRESET_TYPE
from .preset_slots import RAID_PRESET_COUNT as RAID_PRESET_COUNT
from .preset_slots import RIFT_PRESET_COUNT as RIFT_PRESET_COUNT
from .preset_slots import SCARECROW_PRESET_COUNT as SCARECROW_PRESET_COUNT
from .preset_slots import SINGLE_RAID_PRESET_COUNT as SINGLE_RAID_PRESET_COUNT
from .preset_slots import STOCK_ORBITAL_PRESET_COUNT as STOCK_ORBITAL_PRESET_COUNT
from .preset_slots import TETIS_PRESET_COUNT as TETIS_PRESET_COUNT
from .preset_slots import TETIS_ROSTER_SIZE as TETIS_ROSTER_SIZE
from .preset_slots import TOWER_PRESET_COUNT as TOWER_PRESET_COUNT
from .preset_slots import UNEXPLORED_PRESET_COUNT as UNEXPLORED_PRESET_COUNT
from .preset_slots import local_orbital_slot_count as local_orbital_slot_count
from .preset_slots import orbital_slot_count as orbital_slot_count


def choose_preset(user, preset_id, field, base):
    selected, revision = user.get("SelectedPresetId"), user.get("Cas")
    if not isinstance(selected, dict):
        raise ValueError("Invalid saved party selection")
    current = selected.get(
        field, 0 if base in LOCAL_PARTY_BASES or base in (900, 1300, 1700) else None
    )
    if (
        not integer(current)
        or current != 0
        and not base <= current < base + 100
        or type(revision) is not int
        or not 0 <= revision <= MAX_REVISION
    ):
        raise ValueError("Invalid saved party selection or account revision")
    if current == preset_id:
        return False
    if revision == MAX_REVISION:
        raise ValueError("Account revision exceeds the supported range")
    selected[field] = preset_id
    user["Cas"] += 1
    return True


def choose_orbital(user, preset_id):
    return choose_preset(user, preset_id, "InfiniteTower", 400)


def selection_resource(user):
    # User.Apply preserves absent fields. Include the owner ID for resource
    # routing and the complete mode map, whose native Populate replaces it.
    return {key: user[key] for key in ("Id", "Cas", "SelectedPresetId")}


def set_selected(account, body, operation_id):
    if (
        not isinstance(body, dict)
        or set(body) != {"PresetId"}
        or not integer(body["PresetId"])
        or not isinstance(operation_id, str)
        or not 1 <= len(operation_id) <= 200
        or account.needs_prologue()
    ):
        raise ValueError("Select an existing supported party preset after completing the prologue")
    base = body["PresetId"] // 100 * 100
    field = SELECTION_FIELDS.get(base)
    if (
        base == 900
        and body["PresetId"] < base + EXPEDITION_PRESET_COUNT
        and expedition_enabled(account.references)
    ):
        field = "Expedition"
    if field is None or outside_fixed_slots(base, body["PresetId"]):
        raise ValueError("Select an existing supported preset within its mode's slots")
    encoded = json.dumps(body, separators=(",", ":"))
    previous = account.db.execute(
        "SELECT request FROM preset_selection_requests WHERE operation_id=?", (operation_id,)
    ).fetchone()
    profile = account.profile()
    if previous:
        if previous[0] != encoded:
            raise ValueError("Preset selection request identity was reused with different data")
        # A delayed retry must not undo a later choice or restore an old profile.
        return {"User": selection_resource(profile["User"])}
    if base == 900:
        validate_expedition_preset(account.db, profile, body["PresetId"])
    else:
        owned_party_preset(account.db, profile, body["PresetId"], character_list=base == 1700)
    user = profile["User"]
    changed = choose_preset(user, body["PresetId"], field, base)
    with account.db:
        if changed:
            account.db.execute(
                "UPDATE local_account SET profile=? WHERE id=1",
                (json.dumps(profile, separators=(",", ":")),),
            )
        account.db.execute(
            "INSERT INTO preset_selection_requests VALUES(?,?)", (operation_id, encoded)
        )
    return {"User": selection_resource(user)}


def save_party(account, body, operation_id, character_list=False):
    request_field = "CharacterListPreset" if character_list else "PartyPreset"
    response_field = "UserCharacterListPreset" if character_list else "UserPartyPreset2"
    if (
        not isinstance(body, dict)
        or set(body) != {request_field, "SetSelected"}
        or type(body["SetSelected"]) is not bool
        or not isinstance(body[request_field], dict)
        or set(body[request_field]) != {"Id", "Name", "Order", "Characters"}
        or not integer(body[request_field]["Id"])
        or not isinstance(operation_id, str)
        or not 1 <= len(operation_id) <= 200
        or account.needs_prologue()
    ):
        raise ValueError("Save one party preset with a Boolean SetSelected")
    incoming = body[request_field]
    base = incoming["Id"] // 100 * 100
    if not editable_slot(base, incoming["Id"], character_list):
        raise ValueError("Use an available preset slot for this mode and preset type")
    encoded = json.dumps(body, sort_keys=True, separators=(",", ":"))
    previous = account.db.execute(
        "SELECT request FROM preset_edit_requests WHERE operation_id=?", (operation_id,)
    ).fetchone()
    profile = account.profile()
    group = current_group(account.db, character_list, allow_fresh=base in LOCAL_PARTY_BASES)
    if previous:
        if previous[0] != encoded:
            raise ValueError("Preset edit request identity was reused with different data")
        return {response_field: group, "User": selection_resource(profile["User"])}
    matches = [
        i
        for i, p in enumerate(group["Presets"])
        if isinstance(p, dict) and p.get("Id") == incoming["Id"]
    ]
    if len(matches) > 1:
        raise ValueError("Saving requires an unambiguous party preset")
    creating = not matches
    index = matches[0] if matches else len(group["Presets"])
    original = (
        new_definition(account.references, group, incoming, base)
        if creating
        else group["Presets"][index]
    )
    name = incoming["Name"]
    try:
        valid_name = (
            isinstance(name, str)
            and len(name.encode("utf-16le")) // 2 <= 64
            and not any(ord(c) < 32 or ord(c) == 127 for c in name)
        )
    except UnicodeError:
        valid_name = False
    if (
        not valid_name
        or type(incoming["Order"]) is not int
        or type(original.get("Order")) is not int
        or not creating
        and incoming["Order"] != original.get("Order")
    ):
        raise ValueError("Invalid preset name or unsupported preset reordering")
    characters = incoming["Characters"]
    limit = roster_limit(base)
    if not isinstance(characters, list) or len(characters) > limit:
        raise ValueError("Preset exceeds the roster size for this mode")
    canonical = []
    for character in characters:
        if (
            not isinstance(character, dict)
            or "Id" not in character
            or set(character) - {"Id", *GEAR_FIELDS}
        ):
            raise ValueError("Unsupported character preset fields")
        # Native serialization omits nullable gear slots. An absent slot means
        # unequipped, rather than retaining the previous saved equipment.
        canonical.append(
            {"Id": character["Id"], **{key: character.get(key) for key in GEAR_FIELDS}}
        )
    validate_members(profile, canonical, allow_empty=not body["SetSelected"], limit=limit)
    edited = dict(original, Name=name, Characters=canonical)
    changed = edited != original
    revision = group.get("Cas")
    if (
        type(revision) is not int
        or not 0 <= revision <= MAX_REVISION
        or changed
        and revision == MAX_REVISION
    ):
        raise ValueError("Invalid preset group revision")
    if changed:
        if creating:
            group["Presets"].append(edited)
        else:
            group["Presets"][index] = edited
        group["Cas"] += 1
    selected_changed = (
        choose_preset(profile["User"], edited["Id"], SELECTION_FIELDS[base], base)
        if body["SetSelected"]
        else False
    )
    with account.db:
        if changed:
            write_group(account.db, group, character_list)
        if selected_changed:
            account.db.execute(
                "UPDATE local_account SET profile=? WHERE id=1",
                (json.dumps(profile, separators=(",", ":")),),
            )
        account.db.execute("INSERT INTO preset_edit_requests VALUES(?,?)", (operation_id, encoded))
    return {response_field: group, "User": selection_resource(profile["User"])}


def delete_existing(account, body, operation_id, character_list=False):
    response_field = "UserCharacterListPreset" if character_list else "UserPartyPreset2"
    if (
        not isinstance(body, dict)
        or set(body) != {"PresetId"}
        or not integer(body["PresetId"])
        or not isinstance(operation_id, str)
        or not 1 <= len(operation_id) <= 200
        or account.needs_prologue()
    ):
        raise ValueError("Delete an existing preset in a supported slot after the prologue")
    base = body["PresetId"] // 100 * 100
    if not editable_slot(base, body["PresetId"], character_list):
        raise ValueError("Delete an existing preset in a supported slot after the prologue")
    field = SELECTION_FIELDS[base]
    encoded = json.dumps(body, separators=(",", ":"))
    previous = account.db.execute(
        "SELECT request FROM preset_delete_requests WHERE operation_id=?", (operation_id,)
    ).fetchone()
    profile = account.profile()
    group = current_group(account.db, character_list, allow_fresh=base in LOCAL_PARTY_BASES)
    if previous:
        if previous[0] != encoded:
            raise ValueError("Preset deletion request identity was reused with different data")
        # A delayed retry returns current state, without deleting another preset
        # or resurrecting definitions from the immutable captured seed.
        return {response_field: group, "User": selection_resource(profile["User"])}
    matches = [
        i
        for i, preset in enumerate(group["Presets"])
        if isinstance(preset, dict) and preset.get("Id") == body["PresetId"]
    ]
    if len(matches) != 1:
        raise ValueError("Deletion requires one existing unambiguous preset")
    revision = group.get("Cas")
    if type(revision) is not int or not 0 <= revision < MAX_REVISION:
        raise ValueError("Invalid preset group revision")
    user = profile["User"]
    selected = user.get("SelectedPresetId")
    current = selected.get(field, 0) if isinstance(selected, dict) else None
    # Zero means no saved selection. Choosing a replacement remains an explicit
    # client action; deleting a definition never selects an unrelated team.
    selected_changed = choose_preset(
        user, 0 if current == body["PresetId"] else current, field, base
    )
    del group["Presets"][matches[0]]
    group["Cas"] += 1
    with account.db:
        write_group(account.db, group, character_list)
        profile_changed = selected_changed
        if base == 600:
            # Drop both attack layouts before this slot can be reused. Defense
            # is a separate snapshot, even when it shares the preset ID.
            account.db.execute(
                "DELETE FROM colosseum_attack_formations WHERE preset_id=?", (body["PresetId"],)
            )
            formations = profile.get("UserColosseum", {}).get("Formations") or {}
            key = str(body["PresetId"])
            if key in formations:
                del formations[key]
                profile_changed = True
        if profile_changed:
            account.db.execute(
                "UPDATE local_account SET profile=? WHERE id=1",
                (json.dumps(profile, separators=(",", ":")),),
            )
        account.db.execute(
            "INSERT INTO preset_delete_requests VALUES(?,?)", (operation_id, encoded)
        )
    return {response_field: group, "User": selection_resource(user)}
