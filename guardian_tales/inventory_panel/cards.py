# SPDX-License-Identifier: Apache-2.0
"""Collectible cards from the installed catalog and the working save."""

import json
from datetime import datetime, timezone

from guardian_tales.administration.admin_test_items import save_profile
from guardian_tales.content.release import available_in_client
from guardian_tales.rewards.challenges import allocate_reward_item
from guardian_tales.settlement.village import MAX_REVISION, integer

from .equipment_options import effect_display
from .game_save import GameSaveEditor


def card_bonus(option, effects, buffs):
    ident, level = option["OptionId"], option["Level"]
    effect = effects.get(ident)
    if not effect:
        return {"name": f"Option {ident}", "value": f"Lv. {level}"}
    if effect["Name"] == "crit_probability_permill":
        return {"name": "Critical hit chance", "value": f"+{level * effect['CriticalUpAdd']:g}%"}
    display = effect_display(effect, buffs)
    value = display["base"] + level * display["step"]
    unit = display["unit"]
    return {
        "name": display["name"],
        "value": f"Lv. {level}" if unit == "level" else f"{value:+g}{unit}",
    }


class CardInventory(GameSaveEditor):
    def __init__(self, database, catalog, tables):
        super().__init__(database)
        self.catalog = catalog
        self.version = tuple(map(int, catalog.refs.client["version"].split(".")))
        self.specs = {
            i: spec
            for i, spec in catalog.specs.items()
            if spec.get("Type") == "orb" and spec.get("SortingNumber") != -1
        }
        effects = {o["Id"]: o for o in json.loads(tables["options"][1])}
        buffs = {b["Id"]: b for b in json.loads(tables["buffs"][1])}
        self.bonuses = {
            i: [card_bonus(o, effects, buffs) for o in spec.get("StaticOptions") or []]
            for i, spec in self.specs.items()
        }

    def available(self):
        now = datetime.now(timezone.utc)
        return {i for i, spec in self.specs.items() if available_in_client(spec, self.version, now)}

    def info(self):
        with self.reader() as db:
            user = self.profile(db)["User"]
        holders = {
            hero[slot]: hero["CharacterId"]
            for hero in user["Characters"]
            for slot in ("Orb1", "Orb2")
            if hero.get(slot)
        }
        # Equipped slots reference individual inventory copies, not catalog IDs.
        owned = {}
        for item in user["ItemMiscs"]:
            ident = item["ItemId"]
            if ident in self.specs:
                owned.setdefault(ident, None)
                if item["Id"] in holders:
                    owned[ident] = holders[item["Id"]]
        cards = []
        for ident in sorted(self.available()):
            fallback = self.specs[ident]["Name"].removeprefix("orb_").replace("_", " ").title()
            hero = owned.get(ident)
            cards.append(
                dict(
                    spec=ident,
                    name=self.catalog.names.get(ident) or fallback,
                    bonuses=self.bonuses[ident],
                    owned=ident in owned,
                    hero=hero,
                    heroName=(
                        self.catalog.equipment.hero_names.get(hero, f"Hero {hero}")
                        if hero
                        else None
                    ),
                )
            )
        return {"cards": cards, "version": self.inventory_version(user), **self.status()}

    def apply_locked(self, db, body):
        if not isinstance(body, dict) or body.keys() != {"version", "specs"}:
            raise ValueError("Select the missing cards to add.")
        ids = body["specs"]
        if not isinstance(ids, list) or not ids or not all(integer(i, minimum=1) for i in ids):
            raise ValueError("Choose a missing card.")
        selected = set(ids)
        available = self.available()
        if len(selected) != len(ids) or not selected <= available:
            raise ValueError("Choose distinct cards from the current catalog.")
        profile = self.profile(db)
        user = profile["User"]
        if body["version"] != self.inventory_version(user):
            return 409, {"error": "The inventory changed. Review your selection and try again."}
        missing = available.difference(item["ItemId"] for item in user["ItemMiscs"])
        if not selected <= missing or (len(ids) > 1 and selected != missing):
            raise ValueError("Choose one missing card or all missing cards.")
        if user["Cas"] == MAX_REVISION:
            raise ValueError("The save revision has reached its limit.")
        for ident in ids:
            user["ItemMiscs"].append(allocate_reward_item(user, ident))
        save_profile(db, profile)
        return 200, {"added": len(ids), "version": self.inventory_version(user)}
