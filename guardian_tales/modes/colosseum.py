# SPDX-License-Identifier: Apache-2.0
"""Coordinate the local Colosseum lobby, practice battles and transactional saves."""

import json
from datetime import datetime, timedelta
from functools import lru_cache

from guardian_tales.content.regions import GLOBAL, service_for, timezone_for
from guardian_tales.content.static_tables import decode, records
from guardian_tales.core.validation import integer
from guardian_tales.teams.presets import COLOSSEUM_PRESET_COUNT as COLOSSEUM_PRESET_COUNT
from guardian_tales.teams.presets import GEAR_FIELDS as GEAR_FIELDS
from guardian_tales.teams.presets import current_group as current_group
from guardian_tales.teams.presets import owned_party_preset as owned_party_preset
from guardian_tales.teams.presets import validate_members as validate_members

from .colosseum_formations import DEFAULT_POSITIONS as DEFAULT_POSITIONS
from .colosseum_formations import FORMATION_CELLS as FORMATION_CELLS
from .colosseum_formations import PRACTICE_CONFIG as PRACTICE_CONFIG
from .colosseum_formations import (
    SAVE_ATTACK_FORMATION,
    SET_DEFENSE_FORMATION,
    SET_DEFENSE_PRESET,
    attack_formations,
    defense_state,
    save_attack_formation,
    save_defense,
)
from .colosseum_formations import defense_preset as defense_preset
from .colosseum_formations import valid_positions as valid_positions
from .colosseum_practice import ACCOUNT_OPTION_FIELDS as ACCOUNT_OPTION_FIELDS
from .colosseum_practice import END, START, lobby_opponents, practice_battle
from .colosseum_practice import OPPONENT_SLOTS as OPPONENT_SLOTS
from .colosseum_practice import available_team as available_team
from .colosseum_practice import practice_library as practice_library
from .colosseum_practice import practice_opponent as practice_opponent

ENTRY = "/colosseum/enter"
OPPONENTS = "/colosseum/get-opponents"
REFRESH = "/colosseum/refresh-opponents"
RECHALLENGE = "/colosseum/refresh-rechallenge"
RANKING = "/colosseum/get-my-ranking"
RANKINGS = "/colosseum/get-rankings"
BATTLE_RECORDS = "/colosseum/get-battle-records"
BATTLE_INFOS = "/colosseum/get-battle-infos"
DEFENSE_PARTY = "/colosseum/get-defense-party"
OPPONENT_LIST_ROUTES = (OPPONENTS, REFRESH, RECHALLENGE)
READ_ROUTES = (
    ENTRY,
    *OPPONENT_LIST_ROUTES,
    RANKING,
    RANKINGS,
    BATTLE_RECORDS,
    BATTLE_INFOS,
    DEFENSE_PARTY,
)
DEFENSE_MUTATIONS = (SET_DEFENSE_PRESET, SET_DEFENSE_FORMATION)
MUTATIONS = (*DEFENSE_MUTATIONS, SAVE_ATTACK_FORMATION)
BATTLE_ROUTES = (START, END)
ROUTES = (*READ_ROUTES, *BATTLE_ROUTES, *MUTATIONS)


def create_tables(db):
    db.execute(
        "CREATE TABLE IF NOT EXISTS colosseum_defense "
        "(id INTEGER PRIMARY KEY CHECK(id=1), value TEXT NOT NULL)"
    )
    db.execute(
        "CREATE TABLE IF NOT EXISTS colosseum_defense_requests "
        "(operation_id TEXT PRIMARY KEY, route TEXT NOT NULL, request TEXT NOT NULL)"
    )
    db.execute(
        "CREATE TABLE IF NOT EXISTS colosseum_attack_formations "
        "(preset_id INTEGER PRIMARY KEY, positions TEXT NOT NULL)"
    )
    db.execute(
        "CREATE TABLE IF NOT EXISTS colosseum_attack_formation_requests "
        "(operation_id TEXT PRIMARY KEY, route TEXT NOT NULL, request TEXT NOT NULL)"
    )


@lru_cache(maxsize=1)
def practice_season(body, service=GLOBAL):
    _, tables = records(decode(body))
    if "colosseum" not in tables:
        raise ValueError("Missing Colosseum seasons")
    seasons = json.loads(tables["colosseum"][1]).get("Seasons", [])
    # The local lobby uses the latest season with a map in this client.
    return max(
        row["SeasonId"]
        for row in seasons
        if integer(row.get("SeasonId"), minimum=1)
        and integer(row.get("MapId", {}).get(service), minimum=1)
    )


def save(account, route, body, operation_id):
    fields = {
        SET_DEFENSE_PRESET: {"Preset"},
        SET_DEFENSE_FORMATION: {"Positions"},
        SAVE_ATTACK_FORMATION: {"PresetId", "Positions"},
    }
    if (
        route not in fields
        or not isinstance(body, dict)
        or set(body) != fields[route]
        or not isinstance(operation_id, str)
        or not 1 <= len(operation_id) <= 200
        or account.needs_prologue()
    ):
        raise ValueError("Invalid Colosseum team or formation save")
    table = (
        "colosseum_attack_formation_requests"
        if route == SAVE_ATTACK_FORMATION
        else "colosseum_defense_requests"
    )
    encoded = json.dumps(body, sort_keys=True, separators=(",", ":"))
    previous = account.db.execute(
        f"SELECT route, request FROM {table} WHERE operation_id=?",
        (operation_id,),
    ).fetchone()
    if previous and previous != (route, encoded):
        raise ValueError("Colosseum save request identity was reused with different data")

    with account.db:
        if not previous:
            profile = account.profile()
            if route == SAVE_ATTACK_FORMATION:
                save_attack_formation(account, profile, body)
            else:
                save_defense(account, profile, route, body)
            account.db.execute(f"INSERT INTO {table} VALUES(?,?,?)", (operation_id, route, encoded))
        response = read(account, DEFENSE_PARTY, None)
        if route in DEFENSE_MUTATIONS:
            # The lobby polls NextRefresh and fetches new cards when it expires.
            response["UserColosseum"]["NextRefresh"] = "2000-01-01T00:00:00+00:00"
        return response


def read(account, route, request, *, last_served_opponents=()):
    if account.needs_prologue():
        raise ValueError("Complete the prologue before entering Colosseum")
    if route not in (*READ_ROUTES, *BATTLE_ROUTES):
        raise ValueError("Unsupported Colosseum read")
    if route == BATTLE_INFOS:
        if (
            not isinstance(request, dict)
            or set(request) != {"SeasonId", "Tier", "IsAttack"}
            or not integer(request["SeasonId"])
            or type(request["Tier"]) is not int
            or not -0x80000000 <= request["Tier"] <= 0x7FFFFFFF
            or type(request["IsAttack"]) is not bool
        ):
            raise ValueError("Season Stats expects SeasonId, Tier and a Boolean IsAttack")
        return {"Infos": []}
    if route == RECHALLENGE:
        if (
            not isinstance(request, dict)
            or set(request) != {"OpponentId"}
            or not integer(request["OpponentId"], minimum=1)
        ):
            raise ValueError("Select an opponent to refresh for a rematch")
    elif route not in BATTLE_ROUTES and request not in (None, {}):
        if route != ENTRY:
            raise ValueError("This Colosseum read accepts no parameters")
        if (
            not isinstance(request, dict)
            or set(request) != {"IsPartial"}
            or type(request["IsPartial"]) is not bool
        ):
            raise ValueError("Colosseum entry expects a Boolean IsPartial cache hint")
    if route == RANKINGS:
        return {"Rankings": []}
    if route == BATTLE_RECORDS:
        return {"BattleRecords": []}
    profile = account.profile()
    if route == RANKING:
        ranking = profile.get("UserColosseum", {}).get("Ranking")
        if ranking is None:
            ranking = profile["UserRecord"].get("ColosseumRank", 0)
        return {"Ranking": ranking or 0}
    defense, practice_enabled = defense_state(account, profile)
    opponents = lobby_opponents(account.db, profile, defense if practice_enabled else None)
    if route == RECHALLENGE and request["OpponentId"] not in {
        row["User"]["Id"] for row in opponents
    }:
        raise ValueError("Unknown Colosseum rematch opponent")
    if route in BATTLE_ROUTES:
        return practice_battle(route, request, opponents, last_served_opponents)
    opponent_ids = [opponent["User"]["Id"] for opponent in opponents]
    challenges = [0] * len(opponent_ids)
    formations = attack_formations(account, profile)
    now = datetime.now(timezone_for(account.references))
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
    reset = (midnight + timedelta(days=7 - now.weekday())).isoformat()
    # NeedRefresh compares server time to NextRefresh even with a cached empty list.
    # Renew the deadline on list reads as well, including a session crossing a reset.
    lobby = (
        {"Opponents": opponents}
        if route in OPPONENT_LIST_ROUTES
        else {"SeasonUntil": reset, "DefenseBattleRecords": [], "NewSeason": False}
    )
    if route == DEFENSE_PARTY:
        lobby = {"Changed": False}
    if "UserColosseum" in profile:
        return {
            **lobby,
            "UserColosseum": {
                **profile["UserColosseum"],
                "DefensePartyInfo": defense,
                "Formations": formations,
                "OpponentIds": opponent_ids,
                "Challenges": challenges,
                "NextRefresh": reset,
            },
        }
    record = profile["UserRecord"]
    season = practice_season(
        account.references.read_bytes("static_data_get.bin"), service_for(account.references)
    )
    return {
        **lobby,
        "UserColosseum": {
            "SeasonId": season,
            "PrevSeasonId": season,
            "SeasonClaimed": True,
            "Trophy": record.get("ColosseumTrophy", 0),
            "Ranking": record.get("ColosseumRank") or None,
            "Win": 0,
            "Lose": 0,
            "Streak": 0,
            "OpponentIds": opponent_ids,
            "Challenges": challenges,
            "Formations": formations,
            "DefensePartyInfo": defense,
            "RefreshCount": 0,
            "NextRefresh": reset,
            "NextReset": reset,
            "Ticket": {
                "Type": 3,
                "PlayCount": 0,
                "RefillCount": 0,
                "NextCharge": None,
                "NextDailyReset": (midnight + timedelta(days=1)).isoformat(),
                "PlayLimitUpgradeExpireTime": None,
            },
        },
    }
