# SPDX-License-Identifier: Apache-2.0
"""Derive local gameplay catalogs from the selected client's public tables.

Free upgrades and summon weights are the existing offline server policies;
client definitions, pools, prices and progression come from the supplied dump.
"""

import json
from collections import defaultdict

from .dump_equipment import _jewels_and_relics, _weapons
from .dump_heroes import _hero_knowledge, _training, build_summon_catalogs
from .dump_missions import _catalog_reward as _catalog_reward
from .dump_missions import _settlement_missions
from .dump_missions import challenge_groups as challenge_groups
from .dump_missions import festival_shop_catalog as festival_shop_catalog
from .regions import GLOBAL, regional_date, regional_value, service_key, service_timezone
from .versions import DEFAULT_VERSION, client_identity


def build_catalogs(tables, directory, *, version=DEFAULT_VERSION):
    def write(name, value, client=False):
        if client:
            value = {"client": client_identity(version), **value}
        (directory / (name + "_catalog.json")).write_text(
            json.dumps(value, separators=(",", ":")) + "\n", encoding="utf-8"
        )

    heroes = tables["heroes"]
    playable = [r for r in heroes if r.get("Playable")]
    constants = tables["constants"]
    service = service_key(version)
    experience = _training(tables, heroes, write, service)
    build_summon_catalogs(playable, constants, write)
    _stamina_and_tutorial(tables, constants, write)
    _hero_knowledge(tables, playable, experience, write)
    _attendance(tables, write)
    items = tables["items"]
    _weapons(tables, items, write)
    _jewels_and_relics(tables, items, write)
    _offline_modes(tables, write)
    _mastery(tables, write)
    _guild_events(tables, write, service)
    _settlement_missions(tables, write)
    _village_harvest(tables, write)
    _punchking(tables, write)


def _stamina_and_tutorial(tables, constants, write):
    write(
        "stamina_purchase",
        {
            "amount_per_charge": constants["StaminaGemChargeAmount"],
            "gem_prices": constants["StaminaGemChargePrices"],
            "max_storage": constants["MaxStamina"],
            "daily_limit": len(constants["StaminaGemChargePrices"]),
        },
    )
    write(
        "stamina_regen",
        {
            "base_max": constants["MaxStaminaDefault"],
            "interval_minutes": constants["StaminaChargeInterval"],
        },
        True,
    )
    write("tutorial", {"ids": sorted({r["Id"] for r in tables.get("tutorial", [])})})


def _attendance(tables, write):
    attendance = defaultdict(list)
    for row in tables.get("attendance", {}).get("Monthly", []):
        attendance[str(row["GroupId"])].append({"Day": row["Day"], "Rewards": row["Rewards"]})
    if attendance:
        first, active = min(map(int, attendance)), max(map(int, attendance))
        write("attendance", {"origin_group": first, "active_group": active, "groups": attendance})
        write("attendance_mock", {"origin_group": first, "active_group": active, "days": 28}, True)


def _offline_modes(tables, write):
    for name, value in {
        "orbital_entry": {"floors": [r["Id"] for r in tables.get("infinitytowerfloors", [])]},
        "orbital_completion": {"no_rewards": True},
        "orbital_preset": {"count": 5},
        "village_gift_mock": {"cooldown_seconds": 21600},
        "village_obstacle_mock": {"regenerating_specs": {"321002": 57600}},
        "basecamp_harvest": {
            "portal_specs": [200502],
            "min_seconds": 60,
            "debug_mastery_points": 100000000,
        },
    }.items():
        write(name, value, True)


def _mastery(tables, write):
    guardian = tables.get("guardianlevel", {})
    gc = guardian.get("Constants", {})
    write(
        "guardian_mastery",
        {
            "portal_specs": [200502],
            "skills": {
                str(r["SkillId"]): r["SkillCategoryId"] for r in guardian.get("GuardianSkill", [])
            },
            "level_costs": [r["LevelUpExp"] for r in guardian.get("GuardianSkillLevel", [])],
        },
        True,
    )
    write(
        "guardian_mastery_reset",
        {
            "resource_id": gc["SkillResetResource"],
            "cost": gc["SkillResetCost"],
            "cooldown_seconds": gc["SkillResetCoolTime"],
        },
        True,
    )


def _guild_events(tables, write, service=GLOBAL):
    dates = {r["Id"]: r for r in tables.get("seasondate", {}).get("EventPeriod", [])}

    def stamp(value):
        date = regional_date(regional_value(value, service), service)
        return date.astimezone(service_timezone(service)).isoformat()

    raid = tables.get("guildraid2", {})
    details = {r["Id"]: r for r in raid.get("BossDetails", [])}
    seasons = []
    for row in raid.get("Seasons", []):
        date = dates[row["SeasonDateId"]]
        first = next(r for r in raid["Round"] if r["SetId"] == row["RoundSet"] and r["Round"] == 1)
        seasons.append(
            {
                "season_id": row["Id"],
                "boss_set": row["BossSet"],
                "round_set": row["RoundSet"],
                "period": {"from": stamp(date["From"]), "to": stamp(date["To"])},
                "bosses": [
                    {"slot": r["Slot"], "id": r["Id"], "stage_id": details[r["Id"]]["StageId"]}
                    for r in raid["Boss"]
                    if r["SetId"] == row["BossSet"]
                ],
                "first_round": {
                    "number": 1,
                    "score": first["Score"],
                    "buff_level": first["BuffLevel"],
                    "boss_hp_bar": first["BossHpBar"],
                },
            }
        )
    if seasons:
        rc = raid["Constants"]
        write(
            "guild_raid_entry",
            {
                "fresh_local": True,
                "default_season_id": max(r["season_id"] for r in seasons),
                "seasons": seasons,
                "daily_entries": rc["PlayCount"],
                "max_retry": rc["MaxRetryCount"],
                "play_time_ms": rc["PlayTime"],
            },
            True,
        )
    meteor = [
        {"id": r["Id"], "from": stamp(dates[r["SeasonId"]]["From"])}
        for r in tables.get("guildmeteor", {}).get("Seasons", [])
        if r.get("SeasonId") in dates
    ]
    if meteor:
        write("guild_meteor_entry", {"fresh_local": True, "seasons": meteor}, True)


def _village_harvest(tables, write):
    village = tables.get("lobbyvillage", {})
    buildings = {}
    for row in village.get("LobbyBuildings", []):
        value = {"kind": "other"}
        if row["BuildingType"] == "Inn":
            value = {
                "kind": "inn",
                "sp_rate": row["SpProduction"],
                "gold_rate": row["GoldProduction"],
                "sp_storage": row["MaxSpAmount"],
                "gold_storage": row["MaxGoldAmount"],
                "manufacture_max": row["MaxManufactureLevel"],
            }
        elif (
            row["BuildingType"] == "Facility"
            and row.get("FollowerSlots")
            and any(r["Type"] == "Item" for r in row["Effect"])
        ):
            value = {
                "kind": "producer",
                "specialization": row["Specialization"].strip(),
                "slots": row["FollowerSlots"],
                "effects": [
                    {
                        "item_id": r["Id"],
                        "value": r["Value"],
                        "period": r["ProductionPeriod"],
                        "storage": r["MaxItemStorage"],
                    }
                    for r in row["Effect"]
                    if r["Type"] == "Item"
                ],
            }
        buildings[str(row["Id"])] = value
    vc = village.get("Constants", {})
    write(
        "village_harvest",
        {
            "min_seconds": 600,
            "inn_factor": 45,
            "facility_divisor": 10,
            "sp_base_max": vc["DefaultMaxSP"],
            "rarity_bonus": vc["RarityProductionBonus"],
            "match_bonus": vc["SpecializationMatchBonus"],
            "buildings": buildings,
            "followers": {
                str(r["Id"]): {"rarity": r["Rarity"], "specialization": r["Specialization"].strip()}
                for r in tables.get("followers", {}).get("Followers", [])
            },
        },
        True,
    )


def _punchking(tables, write):
    punch = tables.get("guildpunchking", {})
    monsters = {r["Id"]: r for r in punch.get("Monsters", [])}
    latest = sorted(punch.get("Seasons", []), key=lambda r: r["Id"], reverse=True)[:3]
    if len(latest) == 3:
        write(
            "guild_punchking",
            {
                "practice_only": True,
                "variants": [
                    {
                        "id": i,
                        "season_id": r["Id"],
                        "calendar_id": r["SeasonId"],
                        "days": [
                            {
                                "id": n,
                                "monster_id": monsters[n]["MonsterId"],
                                "stage_id": monsters[n]["StageId"],
                                "weak_point": monsters[n]["WeakPoint"],
                                "element": monsters[n]["ElementalType"],
                            }
                            for n in r["Monsters"]
                        ],
                    }
                    for i, r in enumerate(latest, 1)
                ],
            },
            True,
        )
