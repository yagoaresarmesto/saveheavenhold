# SPDX-License-Identifier: Apache-2.0
"""Prepare regional Guild War practice tables without publishing account or selection data."""

import json
import time
from datetime import datetime, timedelta, timezone

from guardian_tales.content.regions import KOREA, service_for, timezone_for
from guardian_tales.content.static_tables import compress, decode, digest

from .raid_static import LOCAL_FROM, LOCAL_TO

FEATURE_ID = 126
OVERLAY_POLICY = 7
ROUND_MODES = {"auto": None, "prep": 24, "combat": 0}
START_INACTIVE = "2000-01-01T00:00:00+00:00"
END_INACTIVE = "2000-01-07T23:59:59+00:00"


def calendar_targets(war, raid, calendar):
    """Validate the shared calendar before applying any practice rules."""
    seasons = war.get("Seasons") if isinstance(war, dict) else None
    if (
        not isinstance(seasons, list)
        or len(seasons) != 1
        or not isinstance(seasons[0], dict)
        or seasons[0].get("Id") != 1
        or seasons[0].get("SeasonDateId") != 5500001
    ):
        raise ValueError("Expected the matching Guild War season 1 and calendar 5500001")
    raid_seasons = raid.get("Seasons") if isinstance(raid, dict) else None
    dates = calendar.get("EventPeriod") if isinstance(calendar, dict) else None
    if (
        not isinstance(raid_seasons, list)
        or not raid_seasons
        or any(
            not isinstance(row, dict) or type(row.get("SeasonDateId")) is not int
            for row in raid_seasons
        )
        or not isinstance(dates, list)
        or any(not isinstance(row, dict) for row in dates)
    ):
        raise ValueError("Invalid Raid/calendar source for Guild War activation")
    raid_ids = {row["SeasonDateId"] for row in raid_seasons}
    war_id = 5500001
    if war_id in raid_ids:
        raise ValueError("Guild War and Raid cannot share a calendar")
    return dates, raid_ids, war_id


def prepare_war(war, previous, round_mode, basic_course):
    """Apply the practice rules to the decoded season and resolve basic-course access."""
    seasons = war["Seasons"]
    shop_group = seasons[0].get("ShopGroupId")
    shops = war.get("ShopSet")
    if (
        type(shop_group) is not int
        or shop_group <= 0
        or not isinstance(shops, list)
        or any(
            not isinstance(row, dict) or type(row.get("GroupId")) is not int or row["GroupId"] <= 0
            for row in shops
        )
    ):
        raise ValueError("Invalid native Guild War season shop group")
    # Each shop row unconditionally resolves absent currency item 21644 for its
    # icon. Native FindAll and SetUI support zero rows, so expose an empty trial
    # shop instead of manufacturing a spec, purchase or reward.
    war["ShopSet"] = [row for row in shops if row["GroupId"] != shop_group]
    constants = war.get("Constants")
    participation = (
        "PlayCoopCoinReward",
        "PlayMultiCoinReward",
        "PlayMultiBattleMedalReward",
        "GetPointPlay",
    )
    if not isinstance(constants, dict) or any(
        type(constants.get(key)) is not int or not 0 <= constants[key] <= 0x7FFFFFFF
        for key in participation
    ):
        raise ValueError("Missing native Guild War participation rewards")
    # Native callbacks append these items locally even with empty AddedItems.
    # Item 21644 is absent; Multi adds medal 21661 from GetPointPlay (offset
    # 0xc4), rather than its named medal field at 0x68. Suppress decorations
    # to keep supported exits rewardless without manufacturing item specs.
    for key in participation:
        constants[key] = 0
    if (
        type(constants.get("MultiBattleRoundStartTime")) is not int
        or not 0 <= constants["MultiBattleRoundStartTime"] <= 24
    ):
        raise ValueError("Invalid native Guild War battle-round start hour")
    if round_mode != "auto":
        # The native predicate compares server time with ContentToday plus this
        # many hours. Preserve the clock and calendar; select only the War round.
        constants["MultiBattleRoundStartTime"] = ROUND_MODES[round_mode]
    stage_set_id = constants.get("SingleStageSetId")
    stage_sets = war.get("CastleStageSet")
    if (
        type(stage_set_id) is not int
        or not isinstance(stage_sets, list)
        or any(not isinstance(row, dict) for row in stage_sets)
    ):
        raise ValueError("Missing native Guild War basic-course stage set")
    matches = [row for row in stage_sets if row.get("Id") == stage_set_id]
    if (
        len(matches) != 1
        or matches[0].get("StageSetType") != "Single"
        or any(
            not isinstance(matches[0].get(key), list)
            for key in ("SiegeStageIds", "DefenceStageIds")
        )
    ):
        raise ValueError("Invalid native Guild War basic-course stage lists")
    # IsSingleModeCleared checks both lists. Waive entry in the practice data
    # without recording any clears in the account.
    if basic_course is None:
        basic_course = (previous or {}).get("basic_course", False)
    if not basic_course:
        for key in ("SiegeStageIds", "DefenceStageIds"):
            matches[0][key] = []
    return basic_course


def apply_calendar(references, previous, now, dates, raid_ids, war_id):
    """Update the active service's dates and retain an unexpired practice window."""
    if now.utcoffset() != timedelta(0):
        raise ValueError("Guild War activation requires a UTC clock")
    local = now.astimezone(timezone_for(references))
    start = local.replace(hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc)
    period = {"from": start.isoformat(), "to": (start + timedelta(days=7)).isoformat()}
    if previous:
        old_start, old_end = (
            datetime.fromisoformat(previous["period"][key]) for key in ("from", "to")
        )
        if old_start <= now < old_end:
            period = previous["period"]
    practice_end = datetime.fromisoformat(period["from"]) - timedelta(seconds=1)
    practice_start = practice_end - timedelta(days=7)
    target_service = service_for(references)
    affected = raid_ids | {war_id}
    found = set()
    for row in dates:
        if row.get("Id") not in affected:
            continue
        if row["Id"] in found:
            raise ValueError("Ambiguous Guild War/Raid calendar")
        found.add(row["Id"])
        stamps = {}
        for key in ("From", "To"):
            if not isinstance(row.get(key), dict) or target_service not in row[key]:
                raise ValueError("Guild War activation needs explicit regional calendar dates")
            stamps[key] = row[key][target_service]
        if row["Id"] == war_id:
            stamps = {"From": period["from"], "To": period["to"]}
        elif stamps == {"From": LOCAL_FROM, "To": LOCAL_TO}:
            # Raid preparation marks the selected season in this parent body.
            # The client sorts by start date and uses its last ended season for practice.
            stamps = {"From": practice_start.isoformat(), "To": practice_end.isoformat()}
            if isinstance(row.get("RewardUntil"), dict) and target_service in row["RewardUntil"]:
                stamps["RewardUntil"] = stamps["To"]
        else:
            stamps = {"From": START_INACTIVE, "To": END_INACTIVE}
        for key, stamp in stamps.items():
            row[key][target_service] = stamp
    if found != affected:
        raise ValueError("Guild War/Raid calendar rows are missing")
    return period, target_service


def unlock_features(items, target_service):
    features = json.loads(items["unlockfeature"][1])
    if (
        not isinstance(features, list)
        or any(not isinstance(row, dict) or type(row.get("Id")) is not int for row in features)
        or len({row["Id"] for row in features}) != len(features)
        or any(row["Id"] == FEATURE_ID for row in features)
    ):
        raise ValueError("Expected matching feature data without an existing GuildWarSingle rule")
    # The native GuildWarSingle enum is 126, absent from this content snapshot.
    # Define the missing no-reward rule for its existing Play > Others handler.
    features.append(
        {
            "Id": FEATURE_ID,
            "Type": "None",
            "Value": {"Default": 0, "Kong": 0, "Switch": 0, "BiliBili": 0},
            "Rewards": [],
            "PriorMenu": "ContentsBook",
            "VersionFrom": {
                service: (
                    ("v3.59" if service == KOREA else "v3.57")
                    if service == target_service
                    else "v9.99"
                )
                for service in ("Kong", "Test", "Switch", "BiliBili", "KakaoKorea", "KakaoGlobal")
            },
        }
    )
    return features


def encode_overlay(lines, items, war, calendar, features, previous):
    feature_text = json.dumps(features, ensure_ascii=False, separators=(",", ":"))
    war_text = json.dumps(war, ensure_ascii=False, separators=(",", ":"))
    text = json.dumps(calendar, ensure_ascii=False, separators=(",", ":"))
    revision = max(
        int(time.time()),
        items["seasondate"][2] + 1,
        (previous or {}).get("static_data_revision", 0) + 1,
    )
    if revision > 0x7FFFFFFF:
        raise ValueError("Guild War static revision exceeds the native range")
    checksum = digest(
        f"local-guild-war-v{OVERLAY_POLICY}\n".encode()
        + items["__checksum__"][1].encode()
        + b"\n"
        + text.encode()
        + b"\n"
        + feature_text.encode()
        + b"\n"
        + war_text.encode()
    )
    updates = [
        ("seasondate", text),
        ("unlockfeature", feature_text),
        ("guildwar", war_text),
        ("__checksum__", checksum),
    ]
    for name, content in updates:
        at = items[name][0]
        lines[at : at + 4] = [
            name + "\n",
            content + "\n",
            str(revision) + "\n",
            digest(content.encode()) + "\n",
        ]
    raw = "".join(lines).encode()
    body = compress(raw)
    if decode(body) != raw:
        raise ValueError("Guild War static compression round trip failed")
    return body, checksum, revision
