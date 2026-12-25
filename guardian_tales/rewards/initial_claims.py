# SPDX-License-Identifier: Apache-2.0
"""Challenge dispatch and initial challenge and pass reward receipts."""

import json

from guardian_tales.accounts.snapshots import is_imported
from guardian_tales.campaigns.campaign import FREE_GEMS, RESERVE_STAMINA
from guardian_tales.rewards.challenges import claim_challenges
from guardian_tales.rewards.missions import (
    FIRST_HERO_CHALLENGE_GEMS,
    FIRST_HERO_CHALLENGE_GROUP,
    FIRST_HERO_CHALLENGE_STEP,
)
from guardian_tales.rewards.passes import (
    FIRST_FESTIVAL_LEVEL,
    FIRST_FESTIVAL_POINTS,
    FIRST_FESTIVAL_SEASON,
    FIRST_PASS_LEVEL,
    FIRST_PASS_SEASON,
    FIRST_PASS_STAMINA,
)


def claim_challenge_missions(account, request, operation_id=None, all_steps=False):
    """Claim configured steps, retaining the legacy first-knight fallback."""
    if (
        is_imported(account.db)
        or all_steps
        or (account.references.directory / "challenge_mission_catalog.json").is_file()
        or isinstance(operation_id, str)
        and account.db.execute(
            "SELECT 1 FROM challenge_mission_requests WHERE operation_id=?", (operation_id,)
        ).fetchone()
    ):
        return claim_challenges(account, request, operation_id, all_steps)
    if (
        not isinstance(request, dict)
        or set(request) != {"missionIds"}
        or not isinstance(request["missionIds"], list)
        or not 1 <= len(request["missionIds"]) <= 32
        or any(
            type(value) is not int or value != FIRST_HERO_CHALLENGE_GROUP
            for value in request["missionIds"]
        )
    ):
        raise ValueError("Only collect-hero challenge group 200's first step is implemented")
    profile = account.profile()
    user, mission = profile["User"], profile["UserMission"]
    if (
        account.needs_prologue()
        or len(user["Characters"]) != 1
        or user["Characters"][0]["CharacterId"] not in (1, 2)
    ):
        raise ValueError("This challenge supports only the saved starting knight")
    key = str(FIRST_HERO_CHALLENGE_GROUP)
    step = mission["ChallengeClaimed"].get(key, 0)
    if type(step) is not int or step not in (0, FIRST_HERO_CHALLENGE_STEP):
        raise ValueError("Later collect-hero challenge steps are not implemented")
    claimed = account.db.execute(
        "SELECT rewards FROM challenge_mission_claims WHERE group_id=? AND step=?",
        (FIRST_HERO_CHALLENGE_GROUP, FIRST_HERO_CHALLENGE_STEP),
    ).fetchone()
    if bool(claimed) != (step == FIRST_HERO_CHALLENGE_STEP):
        raise ValueError("Challenge receipt does not match saved claim progress")
    if claimed:
        return {"User": user, "UserMission": mission, "AddedItems": json.loads(claimed[0])}
    next(a for a in user["Assets"] if a["Id"] == FREE_GEMS)["Amount"] += FIRST_HERO_CHALLENGE_GEMS
    mission["ChallengeClaimed"][key] = FIRST_HERO_CHALLENGE_STEP
    mission["Cas"] += 1
    user["Cas"] += 1
    rewards = [{"Id": 0, "ItemId": FREE_GEMS, "Amount": FIRST_HERO_CHALLENGE_GEMS}]
    with account.db:
        account.db.execute(
            "INSERT INTO challenge_mission_claims VALUES(?,?,?)",
            (FIRST_HERO_CHALLENGE_GROUP, FIRST_HERO_CHALLENGE_STEP, json.dumps(rewards)),
        )
        account.db.execute(
            "UPDATE local_account SET profile=? WHERE id=1",
            (json.dumps(profile, separators=(",", ":")),),
        )
    return {"User": user, "UserMission": mission, "AddedItems": rewards}


def claim_guardian_pass(account, request):
    """Grant only season 58's free level-1 reward, with atomic retry receipts."""
    if request is not None and request != {}:
        raise ValueError("Guardian Pass reward claim accepts no parameters")
    profile = account.profile()
    user, guardian_pass = profile["User"], profile["UserGuardianPass"]
    season = guardian_pass["SeasonId"]
    claimed = guardian_pass["Claimed"]
    if (
        account.needs_prologue()
        or type(season) is not int
        or season not in (0, FIRST_PASS_SEASON)
        or type(guardian_pass["Experience"]) is not int
        or guardian_pass["Experience"] != 0
        or type(guardian_pass["PassType"]) is not int
        or guardian_pass["PassType"] != 0
        or guardian_pass.get("PurchasedGoldPass", False) is not False
        or guardian_pass.get("FreeRewardClaimedList", [])
        or guardian_pass.get("GoldRewardClaimedList", [])
        or guardian_pass["Missions"]
        or set(claimed) != {"Free", "Gold", "Platinum", "ExtraExp"}
        or any(type(value) is not int for value in claimed.values())
        or claimed["Free"] not in (0, FIRST_PASS_LEVEL)
        or any(claimed[key] != 0 for key in ("Gold", "Platinum", "ExtraExp"))
    ):
        raise ValueError("Only the initial free level-1 reward of local season 58 is implemented")
    rewards = [{"Id": 0, "ItemId": RESERVE_STAMINA, "Amount": FIRST_PASS_STAMINA}]
    receipt = account.db.execute(
        "SELECT rewards FROM guardian_pass_claims WHERE season_id=? AND level=?",
        (FIRST_PASS_SEASON, FIRST_PASS_LEVEL),
    ).fetchone()
    if bool(receipt) != (claimed["Free"] == FIRST_PASS_LEVEL) or (
        receipt and (season != FIRST_PASS_SEASON or json.loads(receipt[0]) != rewards)
    ):
        raise ValueError("Guardian Pass receipt does not match saved claim progress")
    if not receipt:
        next(a for a in user["Assets"] if a["Id"] == RESERVE_STAMINA)[
            "Amount"
        ] += FIRST_PASS_STAMINA
        guardian_pass["SeasonId"] = FIRST_PASS_SEASON
        claimed["Free"] = FIRST_PASS_LEVEL
        guardian_pass["Cas"] += 1
        user["Cas"] += 1
        with account.db:
            account.db.execute(
                "INSERT INTO guardian_pass_claims VALUES(?,?,?)",
                (FIRST_PASS_SEASON, FIRST_PASS_LEVEL, json.dumps(rewards)),
            )
            account.db.execute(
                "UPDATE local_account SET profile=? WHERE id=1",
                (json.dumps(profile, separators=(",", ":")),),
            )
    return {"User": user, "UserGuardianPass": guardian_pass, "AddedItems": rewards}


def claim_festival_pass(account, request):
    """Grant only local season 41's free level-1 festival points once."""
    if request is not None and request != {}:
        raise ValueError("Festival Pass reward claim accepts no parameters")
    profile = account.profile()
    festival_pass = profile["UserFestivalPass"]
    season, claimed = festival_pass["SeasonId"], festival_pass["Claimed"]
    if (
        account.needs_prologue()
        or type(season) is not int
        or season not in (0, FIRST_FESTIVAL_SEASON)
        or type(festival_pass["Experience"]) is not int
        or festival_pass["Experience"] != 0
        or type(festival_pass["PassType"]) is not int
        or festival_pass["PassType"] != 0
        or type(festival_pass["Point"]) is not int
        or not 0 <= festival_pass["Point"] <= 0x7FFFFFFF
        or festival_pass["Missions"]
        or not isinstance(festival_pass["Purchase"], dict)
        or set(claimed) != {"Free", "Gold", "Platinum", "ExtraExp"}
        or any(type(value) is not int for value in claimed.values())
        or claimed["Free"] not in (0, FIRST_FESTIVAL_LEVEL)
        or any(claimed[key] != 0 for key in ("Gold", "Platinum", "ExtraExp"))
    ):
        raise ValueError(
            "Only the initial free level-1 reward of local festival season 41 is implemented"
        )
    receipt = account.db.execute(
        "SELECT points FROM festival_pass_claims WHERE season_id=? AND level=?",
        (FIRST_FESTIVAL_SEASON, FIRST_FESTIVAL_LEVEL),
    ).fetchone()
    if (
        bool(receipt) != (claimed["Free"] == FIRST_FESTIVAL_LEVEL)
        or not receipt
        and (festival_pass["Point"] != 0 or festival_pass["Purchase"])
        or (receipt and (season != FIRST_FESTIVAL_SEASON or receipt != (FIRST_FESTIVAL_POINTS,)))
    ):
        raise ValueError("Festival Pass receipt does not match saved claim progress")
    if not receipt:
        festival_pass["SeasonId"] = FIRST_FESTIVAL_SEASON
        festival_pass["Point"] = FIRST_FESTIVAL_POINTS
        claimed["Free"] = FIRST_FESTIVAL_LEVEL
        festival_pass["Cas"] += 1
        with account.db:
            account.db.execute(
                "INSERT INTO festival_pass_claims VALUES(?,?,?)",
                (FIRST_FESTIVAL_SEASON, FIRST_FESTIVAL_LEVEL, FIRST_FESTIVAL_POINTS),
            )
            account.db.execute(
                "UPDATE local_account SET profile=? WHERE id=1",
                (json.dumps(profile, separators=(",", ":")),),
            )
    return {
        "UserFestivalPass": festival_pass,
        "AddedItems": [],
        "AddedPoint": FIRST_FESTIVAL_POINTS,
    }
