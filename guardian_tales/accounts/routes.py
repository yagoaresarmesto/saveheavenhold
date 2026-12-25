# SPDX-License-Identifier: Apache-2.0
"""Account route registration and fallback dispatch after session handlers."""

from guardian_tales.accounts.account_name import ROUTE as ACCOUNT_NAME_ROUTE
from guardian_tales.accounts.my_room import ROUTE as MY_ROOM_ENTRY
from guardian_tales.accounts.my_room import enter as enter_my_room
from guardian_tales.accounts.portrait_frame import ROUTE as PORTRAIT_FRAME_ROUTE
from guardian_tales.accounts.profile_badge import ROUTE as PROFILE_BADGE_ROUTE
from guardian_tales.accounts.profile_badge import select as select_profile_badge
from guardian_tales.accounts.profile_card import read as read_profile_card
from guardian_tales.accounts.representative_character import ROUTE as REPRESENTATIVE_CHARACTER_ROUTE
from guardian_tales.campaigns import story_interactions, story_rewards, story_world_pass
from guardian_tales.campaigns.story_quests import ROUTES as STORY_QUEST_ROUTES
from guardian_tales.heroes import (
    hero_awakening,
    hero_blessing,
    hero_evolution,
    hero_limit_break,
    hero_myth,
    hero_reset,
    training_room,
)
from guardian_tales.heroes.hero_equipment import ALL_ROUTES as HERO_EQUIPMENT_ROUTES
from guardian_tales.heroes.training_room import ROUTE as TRAINING_ROOM_ENTRY
from guardian_tales.heroes.training_room import enter as enter_training_room
from guardian_tales.inventory import (
    inventory_expansion,
    merch_enhance,
    mystery_evolution,
    selection_box,
    weapon_evolution,
)
from guardian_tales.inventory.item_extract import ROUTE as ITEM_EXTRACT_ROUTE
from guardian_tales.inventory.item_lock import ROUTES as ITEM_LOCK_ROUTES
from guardian_tales.inventory.item_sell import ROUTE as ITEM_SELL_ROUTE
from guardian_tales.inventory.jewel_socket import ROUTES as JEWEL_SOCKET_ROUTES
from guardian_tales.modes import colosseum
from guardian_tales.modes.expedition import coop_coins
from guardian_tales.modes.guild import guild_menu, guild_meteor, guild_raid, guild_war
from guardian_tales.modes.tetis import tetis_presets
from guardian_tales.rewards import attendance, equipment_book, festival_missions, offline_ads
from guardian_tales.rewards.festival_shop import check_not_redeemable
from guardian_tales.rewards.guardian_pass import pass_view as guardian_pass_view
from guardian_tales.rewards.live_event_rewards import enroll_scheduled_events
from guardian_tales.rewards.live_events import enter as enter_live_events
from guardian_tales.settlement.village_dispatch import PREPARE as VILLAGE_DISPATCH_PREPARE
from guardian_tales.summons.summon_payment import CHARACTER_ROUTE, WEAPON_ROUTE
from guardian_tales.summons.summon_pickup import check_pickup_exchange
from guardian_tales.summons.summon_selection import select_characters
from guardian_tales.summons.weapon_selection import ROUTE as WEAPON_SELECTION_ROUTE
from guardian_tales.summons.weapon_selection import select as select_summon_weapons
from guardian_tales.summons.weapon_summon import ROUTE as WEAPON_SUMMON_ROUTE
from guardian_tales.teams.preset_order import ROUTE as PRESET_REORDER_ROUTE

ACCOUNT_ROUTES = (
    "/auth/fetch-account",
    "/user/get-user-profile-card",
    *colosseum.ROUTES,
    MY_ROOM_ENTRY,
    TRAINING_ROOM_ENTRY,
    training_room.JOIN,
    training_room.LEAVE,
    training_room.REACTIVATE,
    training_room.REACTIVATE_V2,
    REPRESENTATIVE_CHARACTER_ROUTE,
    ACCOUNT_NAME_ROUTE,
    inventory_expansion.ROUTE,
    PORTRAIT_FRAME_ROUTE,
    PROFILE_BADGE_ROUTE,
    "/user/save-party-member/v2",
    *HERO_EQUIPMENT_ROUTES,
    hero_reset.ROUTE,
    *hero_blessing.ROUTES,
    hero_awakening.ROUTE,
    hero_awakening.RECALL,
    hero_evolution.ROUTE,
    hero_limit_break.ROUTE,
    hero_myth.ROUTE,
    "/guild/list-item-request",
    *guild_menu.GUILD_MENU_ROUTES,
    attendance.GUILD_ROUTE,
    guild_meteor.ROUTE,
    guild_war.ROUTE,
    guild_war.ABANDON,
    guild_war.CASTLES,
    guild_war.CASTLE_DETAIL,
    guild_war.GUILD_SUMMARY,
    guild_war.START_COOP,
    guild_war.END_COOP,
    guild_war.START_MULTI,
    guild_war.END_MULTI,
    guild_war.RECORDS,
    guild_war.RANKING,
    guild_war.COIN_RANKING,
    guild_war.UNLOCK,
    "/guild-raid2/enter",
    guild_raid.START_STAGE,
    guild_raid.END_STAGE,
    *guild_raid.MENU_READ_ROUTES,
    *guild_raid.RANKING_ROUTES,
    "/chat/guild-history/v2",
    "/chat/listen-channel",
    "/collection/list-all",
    "/collection/list-new",
    "/collection/claim-hero-knowledge-all",
    "/heavenholdfarm/collection-all",
    "/pasture/collection-all",
    "/friend2/enter",
    "/friend2/recommend",
    "/friend2/has-changes",
    "/mission/get-user-mission",
    "/mission/claim-beginner-all",
    "/mission/claim-challenge-all",
    "/mission/claim-challenge-all-step",
    "/ad/init-inbox",
    "/guardian-pass/enter",
    "/guardian-pass/claim-all",
    "/festival-pass/enter",
    "/live-event/enter",
    "/festival-pass/claim-all",
    festival_missions.ROUTE,
    "/festival-pass/check-not-redeemable",
    "/festival-pass/redeem-point-rewards",
    coop_coins.ROUTE,
    "/user/exchange-summon-pickup-ticket",
    "/user/charge-stamina-by-gem",
    "/user/charge-stamina",
    "/summon/set-select-character",
    WEAPON_SELECTION_ROUTE,
    "/summon/select-character",
    CHARACTER_ROUTE,
    WEAPON_ROUTE,
    WEAPON_SUMMON_ROUTE,
    "/preset/set-selected-preset",
    "/preset/set-presets",
    tetis_presets.SAVE,
    tetis_presets.DELETE,
    "/preset/delete-preset",
    PRESET_REORDER_ROUTE,
    "/lobby-village/harvest-all",
    "/lobby-village/harvest-basecamp",
    VILLAGE_DISPATCH_PREPARE,
    "/lobby-village/receive-gift",
    "/lobby-village/remove-obstacle",
    "/item/enhance-weapon",
    merch_enhance.ROUTE,
    *mystery_evolution.ROUTES,
    selection_box.ROUTE,
    *weapon_evolution.ROUTES,
    *ITEM_LOCK_ROUTES,
    ITEM_SELL_ROUTE,
    ITEM_EXTRACT_ROUTE,
    "/item/decompose-jewel",
    *JEWEL_SOCKET_ROUTES,
    "/item/upgrade-jewel",
    "/item/upgrade-jewel-from-relic",
    "/item/limitbreak-weapon/v2",
    "/item/change-options",
    "/item/apply-options",
    "/item/engrave-weapon",
    "/item/change-lock-options",
    "/item/change-relic-options/v2",
    "/item/apply-relic-options",
    "/user/guardian-mastery-level-up",
    "/user/reset-guardian-mastery-level",
    "/stage/get-stage-progresses",
    "/stage/start-stage",
    "/stage/start-quest",
    "/stage/progress-quest",
    *STORY_QUEST_ROUTES,
    *story_interactions.ROUTES,
    *story_rewards.ROUTES,
    *story_world_pass.ROUTES,
    "/stage/pick-stage-coins",
    "/stage/beat-monsters",
    "/stage/pick-stage-item",
    "/stage/open-treasure",
    "/stage/interact-substage-item",
    "/stage/end-stage",
    "/user/mark-tutorial",
    "/user/add-character-experience",
    "/auth/check-name",
    "/auth/sign-name",
    "/auth/sign-up/v2",
    "/user/claim-daily-attendance",
)


def read(account, route, request=None):
    if route in colosseum.ROUTES:
        return colosseum.read(account, route, request)
    if route == TRAINING_ROOM_ENTRY:
        return enter_training_room(account, request)
    if route == MY_ROOM_ENTRY:
        return enter_my_room(account, request)
    if route == guild_war.COIN_RANKING:
        return guild_war.coin_rankings(account, request)
    if route == guild_war.RANKING:
        return guild_war.rankings(account, request)
    if route == guild_war.ABANDON:
        return guild_war.abandon_stage(account, request)
    if route == guild_war.RECORDS:
        return guild_war.battle_records(account, request)
    if route == guild_war.END_COOP:
        return guild_war.end_coop(account, request)
    if route == guild_war.START_COOP:
        return guild_war.start_coop(account, request)
    if route == guild_war.START_MULTI:
        return guild_war.start_multi(account, request)
    if route == guild_war.END_MULTI:
        return guild_war.end_multi(account, request)
    if route == guild_war.CASTLES:
        return guild_war.castle_infos(account, request)
    if route == guild_war.CASTLE_DETAIL:
        return guild_war.castle_detail(account, request)
    if route == guild_war.GUILD_SUMMARY:
        return guild_war.guild_summary(account, request)
    if route == guild_war.UNLOCK:
        return guild_war.unlock(account, request)
    if route == guild_war.ROUTE:
        return guild_war.enter(account, request)
    if route == guild_meteor.ROUTE:
        return guild_meteor.enter(account, request)
    if route == guild_raid.END_STAGE:
        return guild_raid.end_stage(account, request)
    if route == guild_raid.START_STAGE:
        return guild_raid.start_stage(account, request)
    if route in guild_raid.MENU_READ_ROUTES:
        return guild_raid.menu_read(account, route, request)
    if route in guild_raid.RANKING_ROUTES:
        return guild_raid.rankings(account, route, request)
    if route == "/guild-raid2/enter":
        return guild_raid.enter(account, request)
    if route in guild_menu.GUILD_MENU_ROUTES:
        return guild_menu.read(account, route, request)
    if route == "/user/get-user-profile-card":
        return read_profile_card(account, request)
    if route == PROFILE_BADGE_ROUTE:
        return select_profile_badge(account, request)
    if route == "/festival-pass/check-not-redeemable":
        return check_not_redeemable(account, request)
    if route == "/summon/set-select-character":
        return select_characters(account, request)
    if route == WEAPON_SELECTION_ROUTE:
        return select_summon_weapons(account, request)
    if route == "/auth/fetch-account":
        profile = enroll_scheduled_events(account, account.profile())
        profile["UserGuardianPass"] = guardian_pass_view(account, profile["UserGuardianPass"])
        return attendance.calendar_profile(account, profile)
    if route == "/mission/get-user-mission":
        return {"UserMission": account.profile()["UserMission"]}
    if route == "/guardian-pass/enter":
        if request is not None and request != {}:
            raise ValueError("Guardian Pass entry accepts no parameters")
        return {
            "UserGuardianPass": guardian_pass_view(account, account.profile()["UserGuardianPass"])
        }
    if route == "/festival-pass/enter":
        if request is not None and request != {}:
            raise ValueError("Festival Pass entry accepts no parameters")
        # Native scene callbacks refresh from the global saved pass record.
        return {"UserFestivalPass": account.profile()["UserFestivalPass"]}
    if route == "/live-event/enter":
        return enter_live_events(account, request)
    if route == "/ad/init-inbox":
        return offline_ads.handle(account, route, request)
    if route == "/user/exchange-summon-pickup-ticket":
        return check_pickup_exchange(account, request)
    if route == "/stage/get-stage-progresses":
        return account.chapter_progresses(request)
    if route == "/guild/list-item-request":
        return {"Requests": []}
    if route == "/chat/guild-history/v2":
        return {"History": []}
    if route == "/chat/listen-channel":
        if (
            not isinstance(request, dict)
            or set(request) != {"Listen", "Since"}
            or type(request["Listen"]) is not bool
            or request["Since"] is not None
        ):
            raise ValueError("Local empty-channel listening requires a null history cursor")
        return {"History": []}
    if route in (equipment_book.ALL, equipment_book.NEW):
        return equipment_book.handle(account, route, request)
    if route == "/heavenholdfarm/collection-all":
        return {"FishCollections": {}, "NewFishes": [], "MaxFishes": []}
    if route == "/pasture/collection-all":
        return {
            "PastureMonsterCollections": {},
            "NewPastureMonsters": [],
            "MaxPastureMonsters": [],
        }
    if route == "/friend2/enter":
        if request is not None and (not isinstance(request, dict) or request):
            raise ValueError("Local empty friend entry accepts no parameters")
        # The profile popup refreshes this dictionary before rendering.
        # Peer records were not captured; do not reset saved UserFriend
        # counters, grant gifts or report an executed social migration.
        return {"FriendInfos": {}, "IsMigrated": False}
    if route == "/friend2/recommend":
        if request is not None and (not isinstance(request, dict) or request):
            raise ValueError("Local empty friend recommendations accept no parameters")
        return {"RecommendInfos": []}
    if route == "/friend2/has-changes":
        return {"Changed": False, "Gift": False}
    raise KeyError("Unsupported account route")
