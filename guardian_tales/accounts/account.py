# SPDX-License-Identifier: Apache-2.0
"""Local account lifecycle and entry points for game requests and offline editors."""

import json

from guardian_tales.campaigns import quest_progress, stages, story_loot, tutorials
from guardian_tales.campaigns.discovery import discover_substage
from guardian_tales.campaigns.monsters import record_defeated_monsters
from guardian_tales.campaigns.story import load_story_catalog, open_eligible_stages
from guardian_tales.content.reference import ReferenceData
from guardian_tales.heroes.characters import new_character
from guardian_tales.heroes.hero_equipment import change as change_hero_equipment
from guardian_tales.heroes.imported_training import train as train_imported_characters
from guardian_tales.heroes.training import initial_knight_training, train_characters
from guardian_tales.inventory.item_extract import extract as extract_items
from guardian_tales.inventory.item_lock import change as change_item_locks
from guardian_tales.inventory.item_sell import sell as sell_items
from guardian_tales.inventory.items import inventory_item
from guardian_tales.inventory.jewel_decompose import decompose as decompose_jewels
from guardian_tales.inventory.jewel_upgrade import upgrade as upgrade_jewel
from guardian_tales.inventory.relic_options import change_or_apply as change_or_apply_relic_options
from guardian_tales.inventory.weapon_engrave import engrave as engrave_weapon
from guardian_tales.inventory.weapon_enhance import enhance as enhance_weapon
from guardian_tales.inventory.weapon_limit_break import limit_break as limit_break_weapon
from guardian_tales.inventory.weapon_option_lock import change_locks as change_weapon_option_locks
from guardian_tales.inventory.weapon_options import (
    change_or_apply as change_or_apply_weapon_options,
)
from guardian_tales.modes.guild import guild_meteor
from guardian_tales.modes.guild.guild_war import lobby_guide_ids as guild_war_lobby_guide_ids
from guardian_tales.rewards import attendance, initial_claims
from guardian_tales.rewards.beginner import claim_beginner
from guardian_tales.rewards.festival_shop import redeem_points
from guardian_tales.rewards.hero_knowledge import claim_hero_knowledge
from guardian_tales.rewards.imported_hero_knowledge import claim as claim_imported_hero_knowledge
from guardian_tales.rewards.stamina_purchase import purchase_stamina
from guardian_tales.rewards.stamina_regen import charge_stamina
from guardian_tales.settlement.basecamp import harvest as harvest_basecamp
from guardian_tales.settlement.mastery import upgrade as upgrade_guardian_mastery
from guardian_tales.settlement.mastery_reset import reset as reset_guardian_mastery
from guardian_tales.settlement.village import harvest as harvest_village
from guardian_tales.settlement.village_gift import receive as receive_village_gift
from guardian_tales.settlement.village_obstacle import remove as remove_village_obstacle
from guardian_tales.summons.summon_draw import draw_characters
from guardian_tales.summons.weapon_summon import draw as draw_weapons
from guardian_tales.teams.party_members import save as save_party_members
from guardian_tales.teams.preset_order import reorder as reorder_party_presets
from guardian_tales.teams.presets import delete_existing as delete_existing_preset
from guardian_tales.teams.presets import save_party as save_party_preset
from guardian_tales.teams.presets import set_selected as set_selected_preset

from . import routes, schema
from .account_name import change as change_account_name
from .account_name import valid_name
from .portrait_frame import select as select_portrait_frame
from .representative_character import select as select_representative_character
from .routes import ACCOUNT_ROUTES as ACCOUNT_ROUTES
from .snapshots import is_imported


def valid_prologue_info(info):
    fields = {"IsMale", "VoiceType", "Weapon1ItemId", "Weapon2ItemId", "BobLindaQuestGrade"}
    return (
        isinstance(info, dict)
        and set(info) == fields
        and type(info["IsMale"]) is bool
        and type(info["VoiceType"]) is int
        and 0 <= info["VoiceType"] <= 2
        and all(
            type(info[k]) is int and 0 <= info[k] <= 0x7FFFFFFF
            for k in ("Weapon1ItemId", "Weapon2ItemId")
        )
        and type(info["BobLindaQuestGrade"]) is int
        and 0 <= info["BobLindaQuestGrade"] <= 255
    )


class AccountStore:
    def __init__(self, db, reference_dir=None, *, initialize=True):
        self.db = db
        self.references = ReferenceData(reference_dir)
        if not initialize:
            # Offline editors bind only after validating the existing schema.
            return
        schema.create_tables(db)
        schema.prepare_profile(db, self.references)
        db.commit()
        catalog = load_story_catalog(self.references)
        if catalog and not self.needs_prologue() and not is_imported(db):
            profile = self.profile()
            if open_eligible_stages(profile, catalog):
                with db:
                    db.execute(
                        "UPDATE local_account SET profile=? WHERE id=1",
                        (json.dumps(profile, separators=(",", ":")),),
                    )

    def profile(self):
        return json.loads(
            self.db.execute("SELECT profile FROM local_account WHERE id=1").fetchone()[0]
        )

    def needs_prologue(self):
        return not is_imported(self.db) and not bool(
            self.db.execute("SELECT 1 FROM prologue_selection WHERE id=1").fetchone()
        )

    def complete_prologue(self, name, info):
        if is_imported(self.db):
            raise ValueError("An imported account cannot repeat the prologue")
        if not valid_name(name) or not valid_prologue_info(info):
            raise ValueError("Invalid prologue selection")
        previous = self.db.execute("SELECT name,info FROM prologue_selection WHERE id=1").fetchone()
        encoded = json.dumps(info, sort_keys=True, separators=(",", ":"))
        if previous:
            if previous != (name, encoded):
                raise ValueError("Prologue already completed with a different selection")
            return self.profile()
        profile = self.profile()
        user = profile["User"]
        weapons = []
        slots = []
        for spec in (info["Weapon1ItemId"], info["Weapon2ItemId"]):
            slots.append(len(weapons) + 1 if spec else None)
            if spec:
                weapons.append(inventory_item(len(weapons) + 1, spec))
        # CharacterSpecId.KnightFemale=1, KnightMale=2 in this client. These
        # public catalog IDs were verified from its initialized static fields.
        knight = new_character(1, 2 if info["IsMale"] else 1, slots[0], slots[1])
        user.update(
            Name=name,
            VoiceType=info["VoiceType"],
            Characters=[knight],
            CharacterIdCounter=1,
            ItemWeapons=weapons,
            ItemIdCounter=len(weapons),
            RepresentativeCharacterId=1,
            Party={"Id": 0, "Characters": [1]},
        )
        with self.db:
            self.db.execute("INSERT INTO prologue_selection VALUES(1,?,?)", (name, encoded))
            profile["UserProgress"]["KnightTraining"] = {
                "Enabled": True,
                "World": 1,
                "Missions": {},
                "SlotRewardId": {},
            }
            self.db.execute(
                "UPDATE local_account SET profile=? WHERE id=1",
                (json.dumps(profile, separators=(",", ":")),),
            )
        return profile

    def claim_attendance(self, now=None, request=None, operation_id=None):
        return attendance.claim_daily(self, request, operation_id, now)

    def claim_guild_attendance(self, request, operation_id):
        result = attendance.claim_guild(self, request, operation_id)
        # A retry can recover a mission update that failed after the claim committed.
        if "GuildMember" not in result or attendance.guild_attended_today(
            self, result["GuildMember"]
        ):
            result.update(guild_meteor.attendance(self))
        return result

    def start_stage(self, request):
        """Enter a configured story stage, retaining the original first-phase fallback."""
        return stages.start_stage(self, request)

    def stage_progress(self, stage_id):
        return stages.stage_progress(self, stage_id)

    def chapter_progresses(self, request):
        return stages.chapter_progresses(self, request)

    def pick_stage_coins(self, request):
        """Collect known stage currencies atomically, once per kind and tilemap key."""
        return stages.pick_stage_coins(self, request)

    def pick_stage_item(self, request):
        return story_loot.pickup(self, request, 4)

    def open_treasure(self, request):
        return story_loot.pickup(self, request, 5)

    def end_stage(self, request):
        """Commit the first phase's clear exit and its first-grade gem reward once."""
        return stages.end_stage(self, request)

    def claim_beginner_missions(self, request):
        return claim_beginner(self, request)

    def claim_challenge_missions(self, request, operation_id=None, all_steps=False):
        """Claim configured steps, retaining the legacy first-knight fallback."""
        return initial_claims.claim_challenge_missions(self, request, operation_id, all_steps)

    def claim_guardian_pass(self, request):
        """Grant only season 58's free level-1 reward, with atomic retry receipts."""
        return initial_claims.claim_guardian_pass(self, request)

    def claim_festival_pass(self, request):
        """Grant only local season 41's free level-1 festival points once."""
        return initial_claims.claim_festival_pass(self, request)

    def add_character_experience(self, request, operation_id=None, *, free=False):
        if is_imported(self.db):
            return train_imported_characters(self, request, operation_id)
        if (self.references.directory / "training_catalog.json").is_file():
            return train_characters(self, request, operation_id, free=free)
        return self._initial_knight_training(request, free=free)

    def _initial_knight_training(self, request, *, free=False):
        return initial_knight_training(self, request, free=free)

    def mark_tutorial(self, request):
        """Persist known UI acknowledgments, keeping gameplay changes separate."""
        war_guides = (
            guild_war_lobby_guide_ids(self, request["tutorialIds"])
            if isinstance(request, dict) and isinstance(request.get("tutorialIds"), list)
            else set()
        )
        return tutorials.mark_tutorial(self, request, war_guides)

    def interact_substage_item(self, request):
        return discover_substage(self, request)

    def start_quest(self, request):
        """Register a known quest in the active stage; progression and rewards are separate."""
        return quest_progress.start_quest(self, request)

    def beat_monsters(self, request):
        return record_defeated_monsters(self, request)

    def progress_quest(self, request):
        """Persist checkpoints in the active configured stage."""
        return quest_progress.progress_quest(self, request)

    def draw_summon_characters(self, request, operation_id, regular=False):
        return draw_characters(self, request, operation_id, regular=regular)

    def draw_summon_weapons(self, request, operation_id, regular=False):
        return draw_weapons(self, request, operation_id, regular=regular)

    def select_party_preset(self, request, operation_id):
        return set_selected_preset(self, request, operation_id)

    def save_party_preset(self, request, operation_id, character_list=False):
        return save_party_preset(self, request, operation_id, character_list)

    def delete_party_preset(self, request, operation_id, character_list=False):
        return delete_existing_preset(self, request, operation_id, character_list)

    def reorder_party_presets(self, request, operation_id):
        return reorder_party_presets(self, request, operation_id)

    def harvest_village(self, request, operation_id, now=None):
        return harvest_village(self, request, operation_id, now)

    def harvest_basecamp(self, request, operation_id, now=None):
        return harvest_basecamp(self, request, operation_id, now)

    def receive_village_gift(self, request, operation_id, now=None):
        return receive_village_gift(self, request, operation_id, now)

    def remove_village_obstacle(self, request, operation_id, now=None):
        return remove_village_obstacle(self, request, operation_id, now)

    def enhance_weapon(self, request, operation_id):
        return enhance_weapon(self, request, operation_id)

    def save_party_members(self, request, operation_id):
        return save_party_members(self, request, operation_id)

    def change_hero_equipment(self, request, operation_id, route):
        return change_hero_equipment(self, request, operation_id, route)

    def select_representative_character(self, request, operation_id):
        return select_representative_character(self, request, operation_id)

    def change_name(self, request, operation_id):
        return change_account_name(self, request, operation_id)

    def select_portrait_frame(self, request, operation_id):
        return select_portrait_frame(self, request, operation_id)

    def change_item_locks(self, request, operation_id, route):
        return change_item_locks(self, request, operation_id, route)

    def sell_items(self, request, operation_id):
        return sell_items(self, request, operation_id)

    def extract_items(self, request, operation_id):
        return extract_items(self, request, operation_id)

    def decompose_jewels(self, request, operation_id):
        return decompose_jewels(self, request, operation_id)

    def upgrade_jewel(self, request, operation_id, route):
        return upgrade_jewel(self, request, operation_id, route)

    def limit_break_weapon(self, request, operation_id):
        return limit_break_weapon(self, request, operation_id)

    def change_or_apply_weapon_options(self, request, operation_id, route):
        return change_or_apply_weapon_options(self, request, operation_id, route)

    def engrave_weapon(self, request, operation_id):
        return engrave_weapon(self, request, operation_id)

    def change_weapon_option_locks(self, request, operation_id):
        return change_weapon_option_locks(self, request, operation_id)

    def change_or_apply_relic_options(self, request, operation_id, route):
        return change_or_apply_relic_options(self, request, operation_id, route)

    def upgrade_guardian_mastery(self, request, operation_id):
        return upgrade_guardian_mastery(self, request, operation_id)

    def reset_guardian_mastery(self, request, operation_id, now=None):
        return reset_guardian_mastery(self, request, operation_id, now)

    def purchase_stamina(self, request, operation_id, now=None):
        return purchase_stamina(self, request, operation_id, now)

    def charge_stamina(self, request, now=None):
        return charge_stamina(self, request, now)

    def claim_hero_knowledge(self, request, operation_id, objective_id=None):
        if is_imported(self.db):
            return claim_imported_hero_knowledge(self, request, operation_id, objective_id)
        return claim_hero_knowledge(self, request, operation_id, objective_id)

    def redeem_festival_points(self, request, operation_id):
        return redeem_points(self, request, operation_id)

    def read(self, route, request=None):
        return routes.read(self, route, request)
