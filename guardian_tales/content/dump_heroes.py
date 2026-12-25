# SPDX-License-Identifier: Apache-2.0
"""Build hero training, summon and knowledge catalogs from client tables."""

from collections import defaultdict

from .regions import GLOBAL, regional_value


def _training(tables, heroes, write, service=GLOBAL):
    exps = tables["exps2"]
    experience = [0] + [r["TotalExps"] for r in exps["LevelExps"]]
    caps = [
        {
            "opened_stage_id": r["OpenedStageId"],
            "max_level": regional_value(r["CharacterMaxLevel"], service),
        }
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
    return experience


def build_summon_catalogs(playable, constants, write):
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


def _hero_knowledge(tables, playable, experience, write):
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
