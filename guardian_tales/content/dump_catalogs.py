# SPDX-License-Identifier: Apache-2.0
"""Derive local gameplay catalogs from the selected client's public tables.

Free upgrades and summon weights are the existing offline server policies;
client definitions, pools, prices and progression come from the supplied dump.
"""

import json
from collections import defaultdict
from datetime import datetime, timezone

from .versions import DEFAULT_VERSION, client_identity


def global_value(value):
    return (
        value.get("KakaoGlobal", value.get("Default", value.get("default")))
        if isinstance(value, dict)
        else value
    )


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
    exps = tables["exps2"]
    experience = [0] + [r["TotalExps"] for r in exps["LevelExps"]]
    caps = [
        {"opened_stage_id": r["OpenedStageId"], "max_level": global_value(r["CharacterMaxLevel"])}
        for r in exps["MaxLevels"]
    ]
    training = {"experience_by_level": experience, "caps": caps}
    write("training", training)
    write(
        "imported_training",
        {
            **training,
            "free_experience": True,
            "character_ids": sorted(r["Id"] for r in heroes),
            "myth_ids": sorted(r["Id"] for r in heroes if r.get("Rank") == 6),
            "limit_break_coefficient": 3,
            "blessing_coefficient": 5,
            "myth_coefficient": 20,
            "max_limit_breaks": exps["Constants"]["MaxLimitBreak"],
            "max_bless_level": len(exps.get("HeroBlessing", [])),
        },
        True,
    )

    base = {
        str(r["Id"]): {"rank": r["Rank"], "category": r["SummonCategory"]}
        for r in playable
        if r.get("Id") == r.get("OriginId")
        and r.get("SummonCategory") in {"Normal", "Story", "Unique"}
    }
    write(
        "summon_draw",
        {
            "heroes": base,
            "origin_by_spec": {
                str(r["Id"]): r["OriginId"] for r in playable if str(r.get("OriginId")) in base
            },
            "category_weights": {"Normal": 75, "Story": 20, "Unique": 5},
            "duplicate_crystals": {
                n: constants["SummonDuplicated" + n + "Character"]
                for n in ("Normal", "Story", "Unique")
            },
            "gem_costs": {"1": constants["GemsForSummon"], "10": constants["GemsForSummonTen"]},
            "ticket_item_id": 110007,
            "selectable_ticket_item_id": 110015,
            "hero_crystal_asset_id": 70009,
            "mileage_asset_id": 70014,
        },
    )
    write(
        "summon_selection",
        {
            "characters": [
                {
                    "Id": i,
                    "CharacterOriginId": int(k),
                    "SummonCategory": "Unique",
                    "SummonEventType": "Character",
                    "IsNew": False,
                }
                for i, (k, r) in enumerate(base.items(), 1)
                if r["category"] == "Unique"
            ]
        },
    )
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

    knowledge = defaultdict(list)
    for row in tables.get("knowledgecollection", {}).get("HeroKnowledge", []):
        knowledge[row["OriginId"]].append(
            {
                "id": row["Id"],
                "type": row["Type"],
                "value": row["Value"],
                "rewards": [
                    {"item_id": r["ItemId"], "amount": r["Amount"]} for r in row.get("Rewards", [])
                ],
            }
        )
    trees = {
        r["OriginId"]: tables.get("awakeningtreenodes", {}).get(r["AwakeningTreeName"], [])
        for r in tables.get("charactertreeconfig", [])
    }
    origins = {
        str(k): {"nodes": list(range(len(trees.get(k, [])))), "objectives": v}
        for k, v in knowledge.items()
    }
    write(
        "imported_hero_knowledge",
        {
            "experience_by_level": experience,
            "heroes": {
                str(r["Id"]): {"origin_id": r["OriginId"], "rank": r["Rank"]}
                for r in playable
                if str(r["OriginId"]) in origins
            },
            "origins": origins,
        },
        True,
    )
    write(
        "hero_knowledge",
        {
            "heroes": {
                str(k): {"knowledge_id": v[0]["id"], "origin_id": k, "rewards": v[0]["rewards"]}
                for k, v in knowledge.items()
                if v and v[0]["type"] == "Get"
            }
        },
    )
    attendance = defaultdict(list)
    for row in tables.get("attendance", {}).get("Monthly", []):
        attendance[str(row["GroupId"])].append({"Day": row["Day"], "Rewards": row["Rewards"]})
    if attendance:
        first, active = min(map(int, attendance)), max(map(int, attendance))
        write("attendance", {"origin_group": first, "active_group": active, "groups": attendance})
        write("attendance_mock", {"origin_group": first, "active_group": active, "days": 28}, True)

    items = tables["items"]
    weapons = [r for r in items if r.get("Type") in {"weapon", "shield", "accessory"}]
    enhancement = tables["weaponenhance"]
    wc = enhancement["Constants"]
    levels = enhancement["LevelExps"]
    hammers = {str(r["Id"]): r["Rarity"] for r in items if r.get("Type") == "limitbreakhammer"}
    write(
        "weapon_limit_break_mock",
        {
            "free": True,
            "weapons": {
                str(r["Id"]): r["OriginRarity"]
                for r in weapons
                if r.get("Rarity") in (4, 5) and r.get("OriginRarity") in (3, 4)
            },
            "hammers": hammers,
            "max_limit_breaks": wc["WeaponMaxLimitBreak"],
        },
        True,
    )
    write(
        "weapon_enhance_debug",
        {
            "free": True,
            "level_total_exps": [r["TotalExps"] for r in levels],
            "weapons": {str(r["Id"]): r["Rarity"] for r in weapons},
            "hammer_exp": {
                str(r["Id"]): levels[r["Level"]]["MaterialExp" + str(r["Rarity"])]
                for r in items
                if r.get("Type") == "enhancehammer"
            },
            "limit_break_coef": wc["WeaponLimitBreakCoef"],
            "max_limit_breaks": wc["WeaponMaxLimitBreak"],
            "myth_coef": wc["WeaponMythCoef"],
        },
        True,
    )
    write(
        "weapon_option_mock",
        {
            "free": True,
            "weapons": {
                str(r["Id"]): {
                    str(o["OptionId"]): [o["MinLevel"], o["MaxLevel"]] for o in r["Options"]
                }
                for r in weapons
                if r.get("Options")
            },
        },
        True,
    )
    engravable = {
        str(r["Id"]): {"origin_rarity": r["OriginRarity"], "options": r["EngraveRandomOptions"]}
        for r in weapons
        if r.get("Rarity") == 4
        and r.get("EngraveRandomOptions")
        and r.get("OriginRarity") in (3, 4)
    }
    write(
        "weapon_engrave_mock",
        {
            "free": True,
            "min_experience": levels[98]["TotalExps"],
            "required_limit_breaks": wc["WeaponMaxLimitBreak"],
            "engrave_coef": wc["WeaponEngraveCoef"],
            "max_ceiling": wc["WeaponEngravingCeiling"],
            "weapons": engravable,
            "hammers": hammers,
        },
        True,
    )
    grades = {r["Grade"]: r for r in tables.get("inlaid", {}).get("JewelGrade", [])}
    jewels = [r for r in items if r.get("Type") == "jewel"]
    write(
        "jewel_decompose_mock",
        {
            "preserve_sources": True,
            "powder_asset_id": 70028,
            "grade_yields": {str(k): r["DecompositionDrop"] for k, r in grades.items()},
            "jewels": {str(r["Id"]): r["Grade"] for r in jewels},
        },
        True,
    )
    write(
        "jewel_upgrade_mock",
        {
            "free": True,
            "always_succeed": True,
            "slot_count": 1,
            "relic_ids": [r["Id"] for r in items if r.get("Type") == "relic"],
            "jewels": {
                str(r["Id"]): {
                    "grade": r["Grade"],
                    "group_id": r["GroupId"],
                    "evolve_to": r.get("EvolveTo", 0),
                    "powder_full": grades[r["Grade"]]["UpgradeNeeded"],
                }
                for r in jewels
            },
        },
        True,
    )
    write(
        "relic_option_mock",
        {
            "free": True,
            "relics": {
                str(r["Id"]): {
                    "1": [
                        {str(o["OptionId"]): [o["MinLevel"], o["MaxLevel"]] for o in row}
                        for row in r.get("BaseOptions", [])
                        if row
                    ],
                    "2": [
                        {str(o["OptionId"]): [o["MinLevel"], o["MaxLevel"]] for o in row}
                        for row in r.get("ChangeOptions", [])
                        if row
                    ],
                }
                for r in items
                if r.get("Type") == "relic"
            },
        },
        True,
    )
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

    dates = {r["Id"]: r for r in tables.get("seasondate", {}).get("EventPeriod", [])}

    def stamp(value):
        value = global_value(value)
        try:
            parsed = datetime.fromisoformat(value)
        except ValueError:
            parsed = datetime.strptime(value, "%Y-%m-%d %H:%M:%S")
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc).isoformat()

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
    _settlement_missions(tables, write)


def _catalog_reward(row, spec):
    kind = spec.get("Type")
    if kind == "goods":
        storage = "asset"
    elif kind in {"weapon", "shield", "accessory"}:
        storage = "unsupported"
    elif kind in {
        "costume",
        "supercostume",
        "card",
        "artifact",
        "character",
        "relic",
        "merch",
    } or spec.get("UseIndividualSlot"):
        storage = "misc"
    else:
        storage = "stackable"
    return {"item_id": row["ItemId"], "amount": row["Amount"], "storage": storage}


def festival_shop_catalog(festival, season, items):
    offers = {}
    for row in festival["Shop"]:
        if row["SetId"] != season["ShopSet"]:
            continue
        rewards = [_catalog_reward(r, items[r["ItemId"]]) for r in row["Rewards"]]
        key = str(row["Id"])
        if key in offers:
            raise ValueError("Duplicate item in Festival shop set")
        offers[key] = {
            "limit": row["ExchangeLimitCount"],
            "owned_misc_ids": [r["item_id"] for r in rewards if r["storage"] == "misc"],
            "price": row["Price"],
            "rewards": rewards,
        }
    return {"season_id": season["Id"], "items": offers}


def _settlement_missions(tables, write):
    from guardian_tales.rewards.challenge_progress import CONDITIONS

    items = {r["Id"]: r for r in tables["items"]}

    def reward(row):
        return _catalog_reward(row, items.get(row["ItemId"], {}))

    missions = tables.get("missions", {})
    groups = {}
    legacy = {}
    legacy_types = {
        "CollectHero": "owned_heroes",
        "SummonCharacter": "hero_draws",
        "CollectGold": "collected_gold",
    }
    for row in missions.get("ChallengeMissionGroup", []):
        if row["Type"] not in CONDITIONS:
            continue
        steps = sorted(
            (r for r in missions["ChallengeMissionDetail"] if r["GroupId"] == row["Id"]),
            key=lambda r: r["Step"],
        )
        if not steps:
            continue
        groups[str(row["Id"])] = {
            "condition": row["Type"],
            "steps": [
                {"threshold": r["Value"], "rewards": [reward(x) for x in r["Rewards"]]}
                for r in steps
            ],
        }
        if row["Type"] in legacy_types:
            legacy[str(row["Id"])] = {
                "condition": legacy_types[row["Type"]],
                "steps": [
                    {
                        "threshold": r["Value"],
                        "rewards": [
                            {"item_id": x["ItemId"], "amount": x["Amount"]} for x in r["Rewards"]
                        ],
                    }
                    for r in steps
                ],
            }
    write("imported_challenge_mission", {"groups": groups}, True)
    write("challenge_mission", {"groups": legacy})
    write(
        "beginner_mission",
        {
            "missions": {
                str(r["Id"]): {
                    "summon_count": r.get("Value", r.get("Key", 1)),
                    "rewards": [reward(x) for x in r["Rewards"]],
                }
                for r in missions.get("BeginnerMission", [])
                if r["Type"] == "SummonCharacter"
            }
        },
    )
    festival = tables.get("festivalpass", {})
    if festival.get("Seasons"):
        current = max(festival["Seasons"], key=lambda r: r["Id"])
        write("festival_shop", festival_shop_catalog(festival, current, items))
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
