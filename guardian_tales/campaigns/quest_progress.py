# SPDX-License-Identifier: Apache-2.0
"""Register active stage quests and advance their checkpoints."""

import json

from guardian_tales.campaigns.campaign import FIRST_CHAPTER_CODE, FIRST_STAGE_ID, STAGE_OPENED
from guardian_tales.campaigns.story import stage_catalog_for
from guardian_tales.campaigns.story_data import load as load_native_story
from guardian_tales.campaigns.story_data import stage_quest
from guardian_tales.campaigns.story_quests import apply_custom, open_stages, save_profile
from guardian_tales.campaigns.story_quests import handle as handle_story_quest


def start_quest(account, request):
    """Register a known quest in the active stage; progression and rewards are separate."""
    stage_id = request.get("StageId") if isinstance(request, dict) else None
    story = stage_catalog_for(account, request)
    story_spec = story.get(str(stage_id)) if story else None
    allowed = {27}
    if stage_id != FIRST_STAGE_ID and story_spec:
        allowed = set(story_spec["quest_ids"])
    elif (account.references.directory / "quest_catalog.json").is_file():
        catalog = account.references.json("quest_catalog.json")
        chapters = catalog.get("chapters") if isinstance(catalog, dict) else None
        ids = chapters.get(str(FIRST_CHAPTER_CODE)) if isinstance(chapters, dict) else None
        if (
            not isinstance(ids, list)
            or not 1 <= len(ids) <= 10000
            or any(type(value) is not int or not 0 < value <= 0x7FFFFFFF for value in ids)
            or len(ids) != len(set(ids))
        ):
            raise ValueError("Invalid external chapter quest catalog")
        allowed.update(ids)
    quest_id = request.get("QuestId") if isinstance(request, dict) else None
    if type(quest_id) is int and type(stage_id) is int:
        _, native, quests = load_native_story(account.references)
        if stage_quest(native, quests, stage_id, quest_id):
            allowed.add(quest_id)
    if (
        not isinstance(request, dict)
        or type(request.get("StageId")) is not int
        or (request["StageId"] != FIRST_STAGE_ID and not story_spec)
        or type(request.get("QuestId")) is not int
        or request["QuestId"] not in allowed
        or request.keys() - {"StageId", "QuestId", "StageCustom"}
    ):
        raise ValueError("Only known stage quests can be registered")
    if account.db.execute("SELECT stage_id FROM campaign_session WHERE id=1").fetchone() != (
        stage_id,
    ):
        raise ValueError("Start the phase before starting its quest")
    profile = account.profile()
    progress = profile["UserProgress"]
    quest_id = request["QuestId"]
    opened = []
    new = not any(quest["Id"] == quest_id for quest in progress["QuestProgresses"])
    if new:
        progress["QuestProgresses"].append(
            {"Id": quest_id, "Grade": -1, "InnerProgress": 0, "CustomStates": {}}
        )
        progress["Cas"] += 1
        targets = quests.get(quest_id, {}).get("PreOpenStages") or []
        opened = [i for i in targets if not progress["StageStates"].get(str(i), 0) & STAGE_OPENED]
        open_stages(progress, targets, native)
    with account.db:
        custom_changed = apply_custom(
            account, profile, stage_id, request.get("StageCustom"), quest_id
        )
        if new or custom_changed:
            save_profile(account, profile)
    # The native success callback adds its own QuestProgress instance.
    # Returning UserProgress here would add the same quest twice in memory.
    return {"OpenedStages": opened}


def progress_quest(account, request):
    """Persist checkpoints in the active configured stage."""
    stage_id = request.get("StageId") if isinstance(request, dict) else None
    if type(stage_id) is int and (
        request.get("QuestId") != 27
        or request.get("StageCustom") is not None
        or type(request.get("InnerProgress")) is int
        and request["InnerProgress"] > 12
    ):
        return handle_story_quest(account, "/stage/progress-quest", request)
    story = stage_catalog_for(account, request)
    story_spec = story.get(str(stage_id)) if story else None
    if (
        not isinstance(request, dict)
        or type(request.get("StageId")) is not int
        or (request["StageId"] != FIRST_STAGE_ID and not story_spec)
        or type(request.get("QuestId")) is not int
        or request["QuestId"] != 27
        or type(request.get("InnerProgress")) is not int
        or not 1 <= request["InnerProgress"] <= 12
        or request.get("StageCustom") is not None
    ):
        raise ValueError("Only initial quest checkpoints without stage unlocks are implemented")
    if account.db.execute("SELECT stage_id FROM campaign_session WHERE id=1").fetchone() != (
        stage_id,
    ):
        raise ValueError("Start the phase before progressing its quest")
    profile = account.profile()
    progress = profile["UserProgress"]
    quest = next((quest for quest in progress["QuestProgresses"] if quest["Id"] == 27), None)
    if quest is None:
        raise ValueError("Start the quest before progressing it")
    checkpoint = request["InnerProgress"]
    if quest["Grade"] >= 0:
        return {"OpenedStages": []}
    if checkpoint > quest["InnerProgress"] + 1:
        raise ValueError("Quest checkpoints must advance sequentially")
    if checkpoint > quest["InnerProgress"]:
        quest["InnerProgress"] = checkpoint
        progress["Cas"] += 1
        with account.db:
            account.db.execute(
                "UPDATE local_account SET profile=? WHERE id=1",
                (json.dumps(profile, separators=(",", ":")),),
            )
    return {"OpenedStages": []}
