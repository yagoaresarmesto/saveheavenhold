# SPDX-License-Identifier: Apache-2.0
"""Build mission and Festival shop catalogs using the same reward storage rules."""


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


def challenge_groups(missions, items, *, only=None):
    from guardian_tales.rewards.challenge_progress import CONDITIONS

    groups = {}
    for row in missions.get("ChallengeMissionGroup", []):
        # Some builds include trailing whitespace in LobbyComplaintClear.
        condition = (row["Type"] or "").strip()
        if condition not in CONDITIONS or not row.get("Enabled", True):
            continue
        if only is not None and only.get(str(row["Id"])) != condition:
            continue
        steps = sorted(
            (r for r in missions["ChallengeMissionDetail"] if r["GroupId"] == row["Id"]),
            key=lambda r: r["Step"],
        )
        if not steps or any(r["Step"] != i for i, r in enumerate(steps, 1)):
            continue
        groups[str(row["Id"])] = {
            "condition": condition,
            "steps": [
                {
                    "threshold": r["Value"],
                    "rewards": [_catalog_reward(x, items[x["ItemId"]]) for x in r["Rewards"]],
                }
                for r in steps
            ],
        }
    return groups


def _settlement_missions(tables, write):
    items = {r["Id"]: r for r in tables["items"]}

    def reward(row):
        return _catalog_reward(row, items.get(row["ItemId"], {}))

    missions = tables.get("missions", {})
    groups = challenge_groups(missions, items)
    legacy = {}
    legacy_types = {
        "CollectHero": "owned_heroes",
        "SummonCharacter": "hero_draws",
        "CollectGold": "collected_gold",
    }
    for key, group in groups.items():
        if group["condition"] in legacy_types:
            legacy[key] = {
                "condition": legacy_types[group["condition"]],
                "steps": [
                    {
                        "threshold": step["threshold"],
                        "rewards": [
                            {"item_id": x["item_id"], "amount": x["amount"]}
                            for x in step["rewards"]
                        ],
                    }
                    for step in group["steps"]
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
