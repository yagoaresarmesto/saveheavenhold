# SPDX-License-Identifier: Apache-2.0
"""Story stage entry, progress, collectibles and completion for local accounts."""

import json

from guardian_tales.campaigns import story_interactions
from guardian_tales.campaigns.campaign import (
    CHARGED_STAMINA,
    FIRST_CLEAR_GEMS,
    FIRST_STAGE_ID,
    FIRST_STAGE_PICKUPS,
    FIRST_STAGE_STAMINA,
    FREE_GEMS,
    RESERVE_STAMINA,
    STAGE_CLEARED,
    STAGE_OPENED,
    STAGE_UNLOCKED,
    encode_stage_progress,
    initial_stage_progresses,
)
from guardian_tales.campaigns.campaign_complete import campaign_test_enabled
from guardian_tales.campaigns.completion import complete_catalog_stage, completion_custom
from guardian_tales.campaigns.story import (
    enter_story_stage,
    leave_story_stage,
    load_story_catalog,
    open_eligible_stages,
    refresh_collectibles,
    stage_catalog_for,
)
from guardian_tales.campaigns.story_data import load as load_native_story
from guardian_tales.campaigns.story_handles import stage_handles
from guardian_tales.campaigns.story_quests import apply_custom, save_profile


def start_stage(account, request):
    """Enter a configured story stage, retaining the original first-phase fallback."""
    catalog = stage_catalog_for(account, request)
    if catalog is not None:
        return enter_story_stage(account, request, catalog)
    if (
        not isinstance(request, dict)
        or type(request.get("StageId")) is not int
        or request["StageId"] != FIRST_STAGE_ID
    ):
        raise ValueError("Stage entry is implemented only for the first story phase")
    if account.needs_prologue():
        raise ValueError("Complete the local prologue before entering a story phase")
    profile = account.profile()
    user, progress = profile["User"], profile["UserProgress"]
    state = progress["StageStates"].get(str(FIRST_STAGE_ID), 0)
    if not state & STAGE_UNLOCKED:
        assets = {asset["Id"]: asset for asset in user["Assets"]}
        charged, reserve = assets[CHARGED_STAMINA], assets[RESERVE_STAMINA]
        if charged["Amount"] + reserve["Amount"] < FIRST_STAGE_STAMINA:
            raise ValueError("Not enough stamina to unlock the first story phase")
        from_charge = min(charged["Amount"], FIRST_STAGE_STAMINA)
        from_reserve = FIRST_STAGE_STAMINA - from_charge
        for asset, amount in ((charged, from_charge), (reserve, from_reserve)):
            asset["Amount"] -= amount
            asset["Spent"] += amount
        progress["StageStates"][str(FIRST_STAGE_ID)] = state | STAGE_OPENED | STAGE_UNLOCKED
        progress["LastPlayedStageId"] = FIRST_STAGE_ID
        progress["Cas"] += 1
        user["Cas"] += 1
    with account.db:
        account.db.execute(
            "INSERT INTO campaign_session VALUES(1,?) ON CONFLICT(id) DO UPDATE SET stage_id=excluded.stage_id",
            (FIRST_STAGE_ID,),
        )
        account.db.execute(
            "UPDATE local_account SET profile=? WHERE id=1",
            (json.dumps(profile, separators=(",", ":")),),
        )
    return {
        "User": user,
        "UserProgress": progress,
        "StageProgress": account.stage_progress(FIRST_STAGE_ID),
    }


def stage_progress(account, stage_id):
    stores = {}
    for category, key, value in account.db.execute(
        "SELECT category,key,value FROM campaign_progress WHERE stage_id=?", (stage_id,)
    ):
        stores.setdefault(category, {})[key] = json.loads(value)
    return encode_stage_progress(stores, story_interactions.stone_count(account.db, stage_id))


def chapter_progresses(account, request):
    if not isinstance(request, dict) or type(request.get("ChapterCode")) is not int:
        raise ValueError("Malformed chapter progress request")
    chapter = request["ChapterCode"]
    progress = account.profile()["UserProgress"]
    chapters, _, _ = load_native_story(account.references)
    if chapter in chapters:
        keys = chapters[chapter]
        result = {"UserProgress": progress}
    else:
        result = initial_stage_progresses(request)
        catalog = load_story_catalog(account.references)
        keys = dict.fromkeys(
            [*result["StageProgresses"], *progress["StageStates"], *(catalog or {})]
        )
        if catalog is not None:
            result["UserProgress"] = progress

    # Campaign test mode initializes the editable local stores from the import.
    # A regular imported save retains its original bytes, including explicit nulls.
    saved = {}
    if not campaign_test_enabled(account.db):
        row = account.db.execute(
            "SELECT stage_progresses FROM imported_account WHERE id=1"
        ).fetchone()
        if row:
            saved = json.loads(row[0])
    result["StageProgresses"] = {
        key: saved[key] if key in saved else account.stage_progress(int(key)) for key in keys
    }
    return result


def pick_stage_coins(account, request):
    """Collect known stage currencies atomically, once per kind and tilemap key."""
    if (
        not isinstance(request, dict)
        or type(request.get("StageId")) is not int
        or not isinstance(request.get("Items"), list)
        or not 1 <= len(request["Items"]) <= 508
    ):
        raise ValueError("Malformed story-stage collectible request")
    stage_id = request["StageId"]
    specs = FIRST_STAGE_PICKUPS
    purple_coin = 71000 + stage_id % 1000000 // 10000
    if stage_id != FIRST_STAGE_ID:
        stage = load_native_story(account.references)[1].get(str(stage_id), {})
        purple_coin = stage.get("purple_coin", purple_coin)
        handles = stage_handles(account.references, stage_id)
        specs = {
            purple_coin: (2, set(handles.get("2", {}).values())),
            70005: (3, set(handles.get("3", {}).values())),
        }
    if len(request["Items"]) > sum(len(keys) for _, keys in specs.values()):
        raise ValueError("Too many collectible records for this story stage")
    pickups = set()
    for item in request["Items"]:
        if (
            not isinstance(item, dict)
            or set(item) != {"Id", "ItemId"}
            or type(item["Id"]) is not int
            or type(item["ItemId"]) is not int
        ):
            raise ValueError("Malformed story-stage collectible")
        spec = specs.get(item["ItemId"])
        if spec is None or item["Id"] not in spec[1]:
            raise ValueError("Unknown story-stage collectible")
        pickups.add((spec[0], item["Id"], item["ItemId"]))
    if account.db.execute("SELECT stage_id FROM campaign_session WHERE id=1").fetchone() != (
        stage_id,
    ):
        raise ValueError("Start the phase before collecting its coins")
    profile = account.profile()
    user = profile["User"]
    with account.db:
        custom_changed = apply_custom(account, profile, stage_id, request.get("StageCustom"))
        added = {}
        for category, key, item_id in sorted(pickups):
            inserted = account.db.execute(
                "INSERT OR IGNORE INTO campaign_progress VALUES(?,?,?,?)",
                (stage_id, category, key, "true"),
            ).rowcount
            if inserted:
                added[item_id] = added.get(item_id, 0) + 1
        if added:
            assets = {asset["Id"]: asset for asset in user["Assets"]}
            for item_id, amount in added.items():
                if item_id == purple_coin and item_id not in assets:
                    assets[item_id] = {
                        "Id": item_id,
                        "Amount": 0,
                        "Spent": 0,
                        "MaxAdj": 0,
                        "NextCharge": None,
                    }
                    user["Assets"].append(assets[item_id])
                if item_id not in assets:
                    raise ValueError("The saved account is missing a collectible asset")
                assets[item_id]["Amount"] += amount
            user["Cas"] += 1
        if added:
            refresh_collectibles(account, profile, stage_id)
        if added or custom_changed:
            save_profile(account, profile)
    return {"User": user}


def end_stage(account, request):
    """Commit the first phase's clear exit and its first-grade gem reward once."""
    if (
        isinstance(request, dict)
        and request.get("IsClearExit") is False
        and str(request.get("StageId")) in load_native_story(account.references)[1]
    ):
        return leave_story_stage(account, request)
    if isinstance(request, dict) and request.get("StageId") != FIRST_STAGE_ID:
        return complete_catalog_stage(account, request)
    if (
        not isinstance(request, dict)
        or type(request.get("StageId")) is not int
        or request["StageId"] != FIRST_STAGE_ID
        or request.get("ExitName") != "exit_forest_1_2"
        or request.get("IsClearExit") is not True
    ):
        raise ValueError("Only the first phase's clear exit is implemented")
    native = load_native_story(account.references)[1]
    custom = request.get("StageCustom")
    if str(FIRST_STAGE_ID) in native and isinstance(custom, dict):
        hit_count, no_damage = completion_custom(
            {k: custom.get(k) for k in ("HitCount", "NoDamage")}
        )
    else:
        hit_count, no_damage = completion_custom(custom)
    profile = account.profile()
    progress, user = profile["UserProgress"], profile["User"]
    state = progress["StageStates"].get(str(FIRST_STAGE_ID), 0)
    completed = account.db.execute(
        "SELECT 1 FROM campaign_completions WHERE stage_id=?", (FIRST_STAGE_ID,)
    ).fetchone()
    live = account.db.execute("SELECT stage_id FROM campaign_session WHERE id=1").fetchone() == (
        FIRST_STAGE_ID,
    )
    if completed and not state & STAGE_CLEARED:
        raise ValueError("Completion receipt does not match the saved phase state")
    if not completed and (not live or not state & STAGE_UNLOCKED):
        raise ValueError("Start the phase before completing it")
    if not state & STAGE_CLEARED:
        quest = next((q for q in progress["QuestProgresses"] if q["Id"] == 27), None)
        glove = account.db.execute(
            "SELECT 1 FROM campaign_item_receipts WHERE stage_id=? AND item_key=?",
            (FIRST_STAGE_ID, "treasure:mole_glove_box"),
        ).fetchone()
        if quest is None or quest["InnerProgress"] < 4 or not glove:
            raise ValueError("Complete the first phase's initial quest steps and glove chest")
    with account.db:
        if live:
            if str(FIRST_STAGE_ID) in native:
                apply_custom(account, profile, FIRST_STAGE_ID, custom)
            if not state & STAGE_CLEARED:
                progress["StageStates"][str(FIRST_STAGE_ID)] = state | STAGE_CLEARED
                progress["Cas"] += 1
                grant = account.db.execute(
                    "INSERT OR IGNORE INTO campaign_grade_claims VALUES(?,?)",
                    (FIRST_STAGE_ID, FIRST_CLEAR_GEMS),
                ).rowcount
                if grant:
                    next(asset for asset in user["Assets"] if asset["Id"] == FREE_GEMS)[
                        "Amount"
                    ] += FIRST_CLEAR_GEMS
                    user["Cas"] += 1
            if not completed:
                account.db.execute(
                    "INSERT INTO campaign_completions VALUES(?,?,?,?)",
                    (FIRST_STAGE_ID, request["ExitName"], hit_count, no_damage),
                )
            if str(FIRST_STAGE_ID) in native:
                refresh_collectibles(account, profile, FIRST_STAGE_ID)
            open_eligible_stages(profile, native | (load_story_catalog(account.references) or {}))
            account.db.execute(
                "DELETE FROM campaign_session WHERE id=1 AND stage_id=?", (FIRST_STAGE_ID,)
            )
            save_profile(account, profile)
    # StageSpec.Rewards and FailRewards are null for this preserved phase.
    # The separate grade reward is the 50 free gems shown on first clear.
    return {
        "User": user,
        "UserProgress": progress,
        "StageState": progress["StageStates"][str(FIRST_STAGE_ID)],
        "StageProgress": account.stage_progress(FIRST_STAGE_ID),
        "AddedItems": [],
    }
