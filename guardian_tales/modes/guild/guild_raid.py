# SPDX-License-Identifier: Apache-2.0
"""Local Guild Raid entry, menus and practice battle requests."""

from datetime import datetime, timedelta, timezone

from guardian_tales.content.regions import timezone_for

from .guild_menu import own_guild
from .raid_catalog import CATALOG as CATALOG
from .raid_catalog import SELECTION as SELECTION
from .raid_catalog import find_season, integer, load_catalog, load_selection, selected_season
from .raid_catalog import validate_attacks as validate_attacks
from .raid_catalog import validate_season as validate_season
from .raid_selection import SELECTION_LOCK as SELECTION_LOCK
from .raid_selection import RaidSelectionChanged as RaidSelectionChanged
from .raid_selection import main as main
from .raid_selection import publish_selection as publish_selection
from .raid_selection import select_season as select_season

ENTRY_ROUTE = "/guild-raid2/enter"
START_STAGE = "/guild-raid2/start-stage"
END_STAGE = "/guild-raid2/end-stage"
MAX_STAGE_DAMAGE = 0x7FFFFFFFFFFFFFFF
GUILD_RANKINGS = "/guild-raid2/get-guild-rankings"
MEMBER_RANKINGS = "/guild-raid2/get-member-rankings"
RANKING_ROUTES = (GUILD_RANKINGS, MEMBER_RANKINGS)
UPDATE_STATUS = "/guild-raid2/update-status"
BATTLE_STATUS = "/guild-raid2/get-battle-status"
LATEST_RECORDS = "/guild-raid2/get-battle-records/latest"
BOSS_RECORDS = "/guild-raid2/get-battle-records/boss"
MEMBER_RECORDS = "/guild-raid2/get-battle-records/member"
ABANDON_STAGE = "/guild-raid2/abandon-stage"
CLAIM_REWARDS = "/guild-raid2/claim-season-rewards"
BATTLE_INFOS = "/guild-raid2/get-battle-infos"
MENU_READ_ROUTES = (
    UPDATE_STATUS,
    BATTLE_STATUS,
    LATEST_RECORDS,
    BOSS_RECORDS,
    MEMBER_RECORDS,
    ABANDON_STAGE,
    CLAIM_REWARDS,
    BATTLE_INFOS,
)


def utc_now():
    return datetime.now(timezone.utc)


def local_context(account):
    if account.needs_prologue() or own_guild(account, None)["Guild"] is None:
        raise ValueError("Local raid reads require completed prologue and owned guild membership")
    return load_catalog(account.references)


def fresh_profile(account):
    profile = account.profile()
    saved = profile.get("UserRaid")
    if saved is not None and (not isinstance(saved, dict) or saved.get("Raid") is not None):
        raise ValueError(
            "Preserved raid progress needs its own validated contract; it is not reset"
        )
    return profile


def start_stage(account, request):
    if (
        not isinstance(request, dict)
        or set(request) != {"BossIdx", "IsFever"}
        or not integer(request["BossIdx"])
        or request["BossIdx"] > 4
        or type(request["IsFever"]) is not bool
    ):
        raise ValueError("Local raid stage entry requires boss slot 1-4 and Boolean IsFever")
    season = selected_season(account.references, local_context(account))
    fresh_profile(account)
    if not any(b["slot"] == request["BossIdx"] for b in season["bosses"]):
        raise ValueError("Requested raid boss slot is not configured")
    # Native success uses its existing boss, round and party to load the stage
    # when Cancelled is false. This trial has no cost or persisted attempt.
    return {"Cancelled": False}


def party_damage_total(damages):
    if (
        not isinstance(damages, list)
        or len(damages) > 4
        or any(type(value) is not int or not 0 <= value <= MAX_STAGE_DAMAGE for value in damages)
    ):
        raise ValueError("Expected up to four nonnegative int64 damages")
    total = sum(damages)
    if total > MAX_STAGE_DAMAGE:
        raise ValueError("Total party damage exceeds the score range")
    return total


def end_stage(account, request):
    if not isinstance(request, dict) or set(request) != {"Damages"}:
        raise ValueError("Local raid completion requires party damages")
    party_damage_total(request["Damages"])
    selected_season(account.references, local_context(account))
    fresh_profile(account)
    # Native end success passes AddedItems to the result event. An empty list
    # closes the free trial without inventory, attempts or raid-progress updates.
    return {"Cancelled": False, "AddedItems": []}


def menu_read(account, route, request):
    if route in (UPDATE_STATUS, ABANDON_STAGE, CLAIM_REWARDS):
        if request is not None and (not isinstance(request, dict) or request):
            raise ValueError("This local raid request accepts no parameters")
        catalog = local_context(account)
        selected_season(account.references, catalog)
        fresh_profile(account)
        if route == ABANDON_STAGE:
            # Offline practice reserves no raid entry or staged damage.
            return {}
        if route == CLAIM_REWARDS:
            # /reset never advertises a season payout for the unranked practice guild.
            return {"GuildRanking": None, "GuildTotalDamage": 0, "AddedItems": []}
        return {"FeverBossIdx": 0, "Round": 1, "RoundExp": 0}
    keys = {
        BATTLE_STATUS: {"SeasonId"},
        LATEST_RECORDS: {"SeasonId", "Count"},
        BOSS_RECORDS: {"SeasonId", "BossId"},
        BATTLE_INFOS: {"SeasonId", "BossId"},
        MEMBER_RECORDS: {"SeasonId", "Day", "UserId"},
    }.get(route)
    if keys is None:
        raise ValueError("Unsupported local raid menu read")
    if (
        not isinstance(request, dict)
        or set(request) != keys
        or any(
            not integer(value, 0 if key in ("Count", "Day") else 1)
            for key, value in request.items()
        )
    ):
        raise ValueError("Local raid history requires exact native integer fields")
    season = find_season(
        local_context(account), request["SeasonId"], load_selection(account.references)
    )
    if route in (BOSS_RECORDS, BATTLE_INFOS) and request["BossId"] not in {
        b["id"] for b in season["bosses"]
    }:
        raise ValueError("Requested raid boss must belong to the requested season")
    if route == MEMBER_RECORDS and request["UserId"] != account.profile()["User"]["Id"]:
        raise ValueError("Local raid member history is available only for the saved local user")
    if route == BATTLE_INFOS:
        return {"Infos": []}
    # These are lists, not a synthetic completed fight or a profile resource.
    return {"Records": []} if route == BATTLE_STATUS else {"BattleRecords": []}


def rankings(account, route, request):
    if (
        route not in RANKING_ROUTES
        or not isinstance(request, dict)
        or set(request) != {"SeasonId"}
        or not integer(request["SeasonId"])
    ):
        raise ValueError("Local raid rankings require a catalogued integer SeasonId")
    # A timed refresh may still carry an earlier selection cached by the client.
    # Accept any known season without changing selection or emitting resources.
    find_season(local_context(account), request["SeasonId"])
    if route == GUILD_RANKINGS:
        # Native CutOff is Dictionary<int32, int64>, not a list or null.
        return {"Rankings": [], "CutOff": {}}
    return {"Rankings": []}


def enter(account, request):
    if (
        not isinstance(request, dict)
        or set(request) != {"IsPartial"}
        or type(request["IsPartial"]) is not bool
    ):
        raise ValueError("Local raid entry requires a Boolean IsPartial")
    season = selected_season(account.references, local_context(account))
    profile = fresh_profile(account)
    now = utc_now().astimezone(timezone_for(account.references))
    try:
        next_reset = (now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    except OverflowError as exc:
        raise ValueError("Local raid reset timestamp exceeds its range") from exc
    # The native resource handler populates the existing UserRaid object and
    # replaces only supplied properties. Omit all other-mode currencies/flags.
    return {
        "UserRaid": {
            "UserId": profile["User"]["Id"],
            "Raid": {
                "SeasonId": season["season_id"],
                "TotalDamage": 0,
                "PlayedGuildId": 0,
                "RoundClaimed": 0,
                "NextReset": next_reset.isoformat(),
                "RetryCount": 0,
                "PlayCount": 0,
                "PlayedCharacters": [],
                "PrevDamage": 0,
            },
        },
        "GuildRaidStatus": {
            "SeasonId": season["season_id"],
            "TotalDamage": 0,
            "PrevSeasonId": 0,
            "PrevDamage": 0,
            "RankRecord": 0,
        },
        "GuildRanking": None,
        "FeverBossIdx": 0,
        "Round": 1,
        "RoundExp": 0,
        "AddedItems": [],
    }
