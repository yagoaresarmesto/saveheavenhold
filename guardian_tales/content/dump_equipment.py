# SPDX-License-Identifier: Apache-2.0
"""Build weapon, jewel and relic catalogs from client tables."""


def _weapons(tables, items, write):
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


def _jewels_and_relics(tables, items, write):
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
