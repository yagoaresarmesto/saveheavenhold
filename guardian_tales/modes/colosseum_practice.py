# SPDX-License-Identifier: Apache-2.0
"""Build local Colosseum opponents and validate practice battles against served lineups."""

import json

from guardian_tales.core.validation import integer
from guardian_tales.teams.presets import GEAR_FIELDS, validate_members

from .colosseum_formations import valid_positions

START = "/colosseum/start-stage/v2"
END = "/colosseum/end-stage/v3"
OPPONENT_SLOTS = 3
ACCOUNT_OPTION_FIELDS = (
    "AccountBuffs",
    "GuardianLevel",
    "GuardianMastery",
    "HeavenHold",
    "HeroCollection",
    "ItemCollection",
)


def practice_library(db, owner):
    # Older saves and read-only previews need no migration.
    if db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='colosseum_practice'"
    ).fetchone():
        row = db.execute("SELECT value FROM colosseum_practice WHERE owner=?", (owner,)).fetchone()
        if row:
            return json.loads(row[0])
    return {"revision": 0, "teams": [], "slots": [None] * OPPONENT_SLOTS}


def available_team(team, profile):
    try:
        validate_members(profile, team["members"])
    except ValueError:
        return False
    if not valid_positions(team["positions"], len(team["members"])):
        return False
    user = profile["User"]
    inventory = {
        str(item["Id"]): item["ItemId"]
        for key in ("ItemWeapons", "ItemMiscs")
        for item in user[key]
    }
    return all(inventory.get(key) == spec for key, spec in team["items"].items())


def practice_opponent(profile, defense, index):
    preset = defense["Preset"]
    owner = profile["User"]
    first_id = 2_000_000_000
    opponent_ids = range(first_id, first_id + OPPONENT_SLOTS)
    if owner["Id"] in opponent_ids:
        raise ValueError("The practice opponent must use a different user ID")
    upgrades = defense.get("upgrades", {})
    roster = {row["Id"]: row for row in owner["Characters"]}
    characters = []
    equipment_ids = set()
    for member in preset["Characters"]:
        hero = dict(roster[member["Id"]])
        for slot in GEAR_FIELDS:
            item = member.get(slot)
            hero["Accessory1" if slot == "Accessory" else slot] = item or None
            if item:
                equipment_ids.add(item)
        if hero.get("Costume"):
            equipment_ids.add(hero["Costume"])
        equipment_ids.update((hero.get("EquipCostumes") or {}).values())
        characters.append(hero)
    opponent_user = {
        key: owner[key]
        for key in ("GuardianExperience", "GuardianMasteryLevel", "Unlocked")
        if key in owner
    }
    party_ids = [row["Id"] for row in characters]
    owner_options = owner.get("Options", {})
    opponent_user.update(
        Cas=0,
        Name=preset.get("Name") or "Practice defense",
        Options={key: owner_options[key] for key in ACCOUNT_OPTION_FIELDS if key in owner_options},
        Party={"Id": 0, "Characters": party_ids},
        Characters=characters,
        ItemWeapons=[
            dict(row, **upgrades.get(str(row["Id"]), {}))
            for row in owner["ItemWeapons"]
            if row["Id"] in equipment_ids
        ],
        ItemMiscs=[row for row in owner["ItemMiscs"] if row["Id"] in equipment_ids],
        ItemStackables=[],
    )
    opponent = {
        "Formation": defense["Formation"],
        "Rank": None,
        "Trophy": profile["UserRecord"].get("ColosseumTrophy", 0),
        "GuildName": "",
    }
    return dict(opponent, User=dict(opponent_user, Id=opponent_ids[index]))


def lobby_opponents(db, profile, fallback):
    library = practice_library(db, profile["User"]["Id"])
    active = {}
    for team in library["teams"]:
        if team["id"] not in library["slots"] or not available_team(team, profile):
            continue
        active[team["id"]] = {
            "Preset": {"Name": team["name"], "Characters": team["members"]},
            "Formation": {"Id": 0, "Positions": team["positions"]},
            "upgrades": team["upgrades"],
        }
    # The client requires three cards even with only one active rival.
    first = next((active[i] for i in library["slots"] if i in active), fallback)
    if not first:
        return []
    return [
        practice_opponent(profile, active.get(key, first), index)
        for index, key in enumerate(library["slots"])
    ]


def practice_battle(route, request, opponents, last_served_opponents):
    if not isinstance(request, dict) or not integer(request.get("OpponentId"), minimum=1):
        raise ValueError("Select the configured local Colosseum opponent")
    opponent = next(
        (
            row
            for row in (*opponents, *last_served_opponents)
            if row["User"]["Id"] == request["OpponentId"]
        ),
        None,
    )
    if opponent is None:
        raise ValueError("Select the configured local Colosseum opponent")
    if route == START:
        if set(request) != {"OpponentId", "OpponentParty", "OpponentPositions"}:
            raise ValueError("Invalid Colosseum practice start")
        # The client starts with its cached card. A tap can precede its automatic list refresh.
        for candidate in (opponent, *last_served_opponents):
            user = candidate["User"]
            if (
                user["Id"] == request["OpponentId"]
                and [row["CharacterId"] for row in user["Characters"]] == request["OpponentParty"]
                and candidate["Formation"]["Positions"] == request["OpponentPositions"]
            ):
                return {}
        raise ValueError("Select a served local Colosseum opponent lineup")
    if (
        set(request) != {"OpponentId", "Result", "Damages", "OpponentLevels"}
        or type(request["Result"]) is not int
        or not isinstance(request["Damages"], list)
        or not isinstance(request["OpponentLevels"], list)
    ):
        raise ValueError("Invalid Colosseum practice result")
    return {"AddedTrophy": 0, "AddedItems": []}
