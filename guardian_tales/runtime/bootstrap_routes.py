# SPDX-License-Identifier: Apache-2.0
"""Registered game routes, sign-in exceptions and local handler tables."""

from guardian_tales.accounts import (
    appearance,
    friend_preferences,
    my_room,
    profile_card,
    profile_stickers,
    visitor_gifts,
)
from guardian_tales.accounts.account import ACCOUNT_ROUTES
from guardian_tales.heroes import (
    equipment_repair,
    guardian_level,
    hero_ascent,
    hero_revert,
    knight_training,
    training_unlock,
)
from guardian_tales.inventory import (
    awakening_materials,
    engrave_reroll,
    evolution_stone_exchange,
    merch_trade,
    relic_forge,
    retired_raid_currency,
)
from guardian_tales.lobby_ui import lobby_shop
from guardian_tales.lobby_ui.lobby import LOBBY_ROUTES
from guardian_tales.lobby_ui.play_menu import PLAY_MENU_ROUTES
from guardian_tales.modes import (
    arena_practice,
    classic_coop,
    deathmatch_practice,
    garage,
    mini_games,
    rift,
    single_raid,
    solo_dungeons,
)
from guardian_tales.modes.expedition import (
    coop_practice,
    coop_presets,
    coop_room,
    expedition,
    unexplored,
)
from guardian_tales.modes.guild import (
    guild_arcade,
    guild_local,
    guild_meteor,
    guild_requests,
    guild_war_actions,
    scarecrow,
)
from guardian_tales.modes.guild.punchking import ROUTES as PUNCHKING_ROUTES
from guardian_tales.modes.kamazone import (
    kamazone_economy,
    kamazone_practice,
    kamazone_preview,
    kamazone_run,
)
from guardian_tales.modes.orbital.orbital import (
    ORBITAL_ENTRY_ROUTE,
    ORBITAL_EXIT_ROUTE,
    ORBITAL_FORMATION_ROUTE,
)
from guardian_tales.modes.tetis import tetis
from guardian_tales.rewards import (
    achievement_claims,
    achievements,
    coffee_grinders,
    daily_compass,
    equipment_book,
    guardian_pass,
    hero_growth_event,
    inbox,
    live_bingo,
    live_event_rewards,
    live_gacha,
    live_marble,
    live_points,
    live_quiz,
    live_roulette,
    live_slime_juice,
    live_web,
    offline_ad_actions,
    offline_ads,
    one_act_play,
    return_event,
)
from guardian_tales.settlement import (
    heavenhold_farm,
    heavenhold_shops,
    legacy_basecamp,
    legacy_buildings,
    legacy_gift,
    legacy_harvest,
    legacy_heavenhold,
    pasture,
    village_buildings,
    village_complaints,
    village_outpost,
    village_purchase,
    village_tickets,
)
from guardian_tales.summons import collab_mileage, summon_festival
from guardian_tales.summons import history as summon_history
from guardian_tales.teams import multi_presets, preset_reads

PUSH_MODE_HANDLERS = {
    **dict.fromkeys(coop_room.ROUTES, coop_room.respond),
    **dict.fromkeys(arena_practice.ROUTES, arena_practice.respond),
    **dict.fromkeys(deathmatch_practice.ROUTES, deathmatch_practice.respond),
}

LOCAL_MODE_HANDLERS = {
    **dict.fromkeys(offline_ad_actions.ACTIONS, offline_ad_actions.handle),
    lobby_shop.BUY: lobby_shop.handle,
    offline_ads.CLAIM: offline_ads.handle,
    profile_card.SUMMARY: profile_card.summary,
    **dict.fromkeys(profile_stickers.ROUTES, profile_stickers.handle),
    **dict.fromkeys(friend_preferences.ROUTES, friend_preferences.handle),
    **dict.fromkeys(visitor_gifts.ROUTES, visitor_gifts.handle),
    **dict.fromkeys(achievements.ROUTES, achievements.read),
    **dict.fromkeys(achievement_claims.ROUTES, achievement_claims.handle),
    **dict.fromkeys(guild_local.ROUTES, guild_local.handle),
    hero_ascent.ROUTE: hero_ascent.handle,
    **dict.fromkeys(equipment_repair.ROUTES, equipment_repair.handle),
    village_purchase.ROUTE: village_purchase.handle,
    legacy_heavenhold.ENTER: legacy_heavenhold.enter,
    **dict.fromkeys(legacy_basecamp.ROUTES, legacy_basecamp.handle),
    **dict.fromkeys(legacy_buildings.ROUTES, legacy_buildings.handle),
    legacy_gift.ROUTE: legacy_gift.receive,
    **dict.fromkeys(legacy_harvest.ROUTES, legacy_harvest.handle),
    **dict.fromkeys(heavenhold_shops.ROUTES, heavenhold_shops.handle),
    **dict.fromkeys(village_complaints.ROUTES, village_complaints.handle),
    **dict.fromkeys(village_outpost.ROUTES, village_outpost.handle),
    **dict.fromkeys(village_tickets.ROUTES, village_tickets.handle),
    summon_history.ROUTE: summon_history.read,
    **dict.fromkeys(awakening_materials.ROUTES, awakening_materials.handle),
    **dict.fromkeys(evolution_stone_exchange.ROUTES, evolution_stone_exchange.handle),
    **dict.fromkeys(relic_forge.ROUTES, relic_forge.handle),
    **dict.fromkeys(retired_raid_currency.ROUTES, retired_raid_currency.handle),
    collab_mileage.ROUTE: collab_mileage.handle,
    summon_festival.ROUTE: summon_festival.handle,
    **dict.fromkeys(merch_trade.ROUTES, merch_trade.handle),
    coop_presets.APPLY: coop_presets.handle,
    **dict.fromkeys((*daily_compass.ROUTES, daily_compass.READ), daily_compass.handle),
    coffee_grinders.ROUTE: coffee_grinders.handle,
    **dict.fromkeys(inbox.ROUTES, inbox.handle),
    **dict.fromkeys(live_event_rewards.ROUTES, live_event_rewards.handle),
    **dict.fromkeys(live_bingo.ROUTES, live_bingo.handle),
    **dict.fromkeys(live_gacha.ROUTES, live_gacha.handle),
    **dict.fromkeys(live_marble.ROUTES, live_marble.handle),
    **dict.fromkeys(live_points.ROUTES, live_points.handle),
    **dict.fromkeys(live_web.ROUTES, live_web.handle),
    **dict.fromkeys(hero_revert.ROUTES, hero_revert.handle),
    **dict.fromkeys(coop_practice.ROUTES, coop_practice.handle),
    **dict.fromkeys(live_quiz.ROUTES, live_quiz.handle),
    live_roulette.ROUTE: live_roulette.handle,
    **dict.fromkeys(live_slime_juice.ROUTES, live_slime_juice.handle),
    **dict.fromkeys(hero_growth_event.ROUTES, hero_growth_event.handle),
    **dict.fromkeys(return_event.ROUTES, return_event.handle),
    **dict.fromkeys(one_act_play.ROUTES, one_act_play.handle),
    **dict.fromkeys(appearance.ROUTES, appearance.handle),
    **dict.fromkeys(my_room.ACTIONS, my_room.handle),
    **dict.fromkeys(engrave_reroll.ROUTES, engrave_reroll.handle),
    **dict.fromkeys(guardian_level.ROUTES, guardian_level.handle),
    **dict.fromkeys(guardian_pass.ROUTES, guardian_pass.handle),
    **dict.fromkeys(unexplored.ROUTES, unexplored.handle),
    **dict.fromkeys(equipment_book.ROUTES, equipment_book.handle),
    **dict.fromkeys(guild_war_actions.ROUTES, guild_war_actions.handle),
    **dict.fromkeys(kamazone_economy.ROUTES, kamazone_economy.handle),
    **dict.fromkeys(guild_arcade.ROUTES, guild_arcade.handle),
    **dict.fromkeys(solo_dungeons.TOWER_ROUTES, solo_dungeons.tower),
    **dict.fromkeys(rift.ROUTES, rift.handle),
    **dict.fromkeys(garage.ROUTES, garage.handle),
    **dict.fromkeys(heavenhold_farm.ROUTES, heavenhold_farm.handle),
    **dict.fromkeys(pasture.ROUTES, pasture.handle),
    **dict.fromkeys(guild_meteor.ROUTES, guild_meteor.handle),
    **dict.fromkeys(guild_requests.ROUTES, guild_requests.handle),
}

LOCAL_MODE_READS = {
    guild_local.CHECK,
    *heavenhold_shops.READS,
    profile_card.SUMMARY,
    profile_stickers.OPEN,
    *achievements.ROUTES,
    summon_history.ROUTE,
    daily_compass.READ,
    inbox.LIST,
    *unexplored.READS,
    *equipment_book.READS,
    *heavenhold_farm.READS,
    pasture.ENTER,
    pasture.COLLECTION,
    guild_arcade.ENTER,
    guild_requests.LIST,
    kamazone_economy.EXCEPT,
    *guild_meteor.READS,
    *guild_war_actions.READS,
}

BOOTSTRAP_ROUTES = (
    "/auth/get-server-info",
    "/announcement/all",
    "/auth/sign-in",
    "/auth/sign-up",
    "/auth/get-previews",
    "/auth/unpause",
    "/auth/get-server-time",
    "/static-data/resource-url",
    "/static-data/device-specific-settings",
    "/static-data/in-app-product-ids",
    "/static-data/get",
    "/static-data/check-update",
    *ACCOUNT_ROUTES,
    *mini_games.ROUTES,
    *(r for r in LOCAL_MODE_HANDLERS if r not in ACCOUNT_ROUTES and r not in LOBBY_ROUTES),
    *LOBBY_ROUTES,
    *PLAY_MENU_ROUTES,
    *preset_reads.ROUTES,
    *PUSH_MODE_HANDLERS,
    *village_buildings.ROUTES,
    *knight_training.ROUTES,
    training_unlock.ROUTE,
    *expedition.ROUTES,
    *multi_presets.ROUTES,
    *classic_coop.ROUTES,
    *tetis.ROUTES,
    *kamazone_preview.ROUTES,
    kamazone_practice.SAVE,
    *kamazone_run.ROUTES,
    ORBITAL_ENTRY_ROUTE,
    ORBITAL_EXIT_ROUTE,
    ORBITAL_FORMATION_ROUTE,
    *PUNCHKING_ROUTES,
    *scarecrow.ROUTES,
    *single_raid.ROUTES,
)
STATIC_SEEDS = {
    "/static-data/resource-url": ("resource_urls.bin", 2),
    "/static-data/in-app-product-ids": ("product_ids.bin", 2),
    "/static-data/get": ("static_data_get.bin", 2),
    "/static-data/check-update": ("static_data_check.bin", 1),
}

# A registered route requires sign-in unless the client needs it during startup.
PRE_SIGN_IN_ROUTES = frozenset(
    (
        "/auth/get-server-info",
        "/announcement/all",
        "/auth/sign-in",
        "/auth/sign-up",
        "/auth/get-previews",
        "/auth/sign-up/v2",
        "/static-data/device-specific-settings",
        *STATIC_SEEDS,
    )
)
