# SPDX-License-Identifier: Apache-2.0
"""Saved progress for challenge types verified against the matching native helper."""

import json
from functools import lru_cache

from guardian_tales.campaigns.campaign import CHARGED_STAMINA, RESERVE_STAMINA
from guardian_tales.modes.guild.raid_static import source_tables

from .imported_hero_knowledge import opened_nodes

ROSTER_CONDITIONS = {"AwakeningSkill", "UniqueHeroFullLimitBreak"}
MAX_INT = 0x7FFFFFFF
MAX_LONG = 0x7FFFFFFFFFFFFFFF
RECORD_FIELDS = {
    "SummonCharacter": "SummonCharacterCount",
    "SummonEquip": "SummonWeaponCount",
    "Attendance": "LoginDayCount",
    "EvolveCharacters": "EvolveCharacterCount",
    "LimitBreak": "LimitBreakCharacterCount",
    "CraftMerch": "CraftMerchCount",
}
MISC_FIELDS = {
    "BlessCharacters": "BlessCharacterCount",
    "EngraveWeapons": "EngraveWeaponCount",
    "MythCharacters": "MythCharacterCount",
    "DecomposeJewel": "DecomposeJewelCount",
    "LobbyComplaintClear": "ComplaintClear",
}
CONDITIONS = (
    frozenset(RECORD_FIELDS)
    | frozenset(MISC_FIELDS)
    | ROSTER_CONDITIONS
    | {"CollectHero", "CollectGold", "UseStamina", "TowerInfinityClear"}
)


def integer(value, maximum=MAX_INT):
    return type(value) is int and 0 <= value <= maximum


@lru_cache(maxsize=4)
def roster_rules(body, condition):
    tables = source_tables(body)

    def rows(name):
        return json.loads(tables[name][1])

    try:
        heroes = [h for h in rows("heroes") if h.get("Playable") is True]
        if condition == "UniqueHeroFullLimitBreak":
            maximum = rows("exps2")["Constants"]["MaxLimitBreak"]
            if not integer(maximum) or not maximum:
                raise ValueError("Invalid maximum hero limit breaks")
            return {h["Id"]: h["SummonCategory"] == "Unique" for h in heroes}, maximum
        layouts = rows("awakeningtreenodes")
        by_origin = {
            r["OriginId"]: tuple(n % 1000 for n in layouts[r["AwakeningTreeName"]])
            for r in rows("charactertreeconfig")
        }
        return {h["Id"]: by_origin.get(h["OriginId"], ()) for h in heroes}, None
    except (KeyError, TypeError) as exc:
        raise ValueError(f"Missing hero tables for {condition}") from exc


def roster_progress(user, condition, references):
    heroes = user.get("Characters")
    if not isinstance(heroes, list) or references is None:
        raise ValueError("Hero challenges require owned characters and installed hero tables")
    specs, maximum = roster_rules(references.read_bytes("static_data_get.bin"), condition)
    value = 0
    seen = set()
    for hero in heroes:
        if not isinstance(hero, dict):
            raise ValueError("Invalid owned hero for challenge progress")
        ident, spec = hero.get("Id"), hero.get("CharacterId")
        if (
            not integer(ident)
            or not ident
            or ident in seen
            or not integer(spec)
            or spec not in specs
        ):
            raise ValueError("Invalid owned hero for challenge progress")
        seen.add(ident)
        if condition == "AwakeningSkill":
            value += opened_nodes(hero.get("AwakeningTree"), specs[spec])
        else:
            breaks = hero.get("LimitBreaks", 0)
            if not integer(breaks, maximum):
                raise ValueError("Invalid saved hero limit breaks")
            value += specs[spec] and breaks == maximum
    return value


def progress_value(profile, condition, references=None):
    user, record = profile["User"], profile["UserRecord"]
    if condition in RECORD_FIELDS:
        value = record.get(RECORD_FIELDS[condition], 0)
    elif condition in MISC_FIELDS:
        misc = record.get("Misc")
        if misc is not None and not isinstance(misc, dict):
            raise ValueError("Invalid saved miscellaneous challenge counters")
        value = (misc or {}).get(MISC_FIELDS[condition], 0)
    elif condition in ROSTER_CONDITIONS:
        value = roster_progress(user, condition, references)
    elif condition == "CollectHero":
        characters = user.get("Characters")
        if not isinstance(characters, list):
            raise ValueError("Invalid saved hero collection")
        value = len(characters)
    elif condition == "TowerInfinityClear":
        tower = profile["UserProgress"].get("TowerInfinity")
        if not isinstance(tower, dict):
            raise ValueError("Invalid saved Orbital progress")
        value = tower.get("Floor", 0)
    elif condition in ("CollectGold", "UseStamina"):
        ids = (70001,) if condition == "CollectGold" else (CHARGED_STAMINA, RESERVE_STAMINA)
        values = []
        for asset_id in ids:
            matches = [a for a in user["Assets"] if a.get("Id") == asset_id]
            if len(matches) != 1 or not integer(matches[0].get("Spent"), MAX_LONG):
                raise ValueError("Invalid saved asset spending for challenge progress")
            asset = matches[0]
            value = asset["Spent"]
            if condition == "CollectGold":
                if not integer(asset.get("Amount")):
                    raise ValueError("Invalid saved gold balance")
                value += asset["Amount"]
            values.append(value)
        value = sum(values)
        if condition == "CollectGold":
            value = min(value, MAX_INT)
    else:
        raise ValueError("Challenge condition does not have a verified saved-state evaluator")
    if not integer(value):
        raise ValueError("Invalid saved challenge progress or native Int32 overflow")
    return value
