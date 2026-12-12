# SPDX-License-Identifier: Apache-2.0
"""Collectible cards from the installed catalog and the working save."""

import json

from .collectibles import CollectibleInventory
from .equipment_options import effect_display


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


class CardInventory(CollectibleInventory):
    def __init__(self, database, catalog, tables):
        super().__init__(database, catalog, {"orb"}, "cards")
        effects = {o["Id"]: o for o in json.loads(tables["options"][1])}
        buffs = {b["Id"]: b for b in json.loads(tables["buffs"][1])}
        self.bonuses = {
            i: [card_bonus(o, effects, buffs) for o in spec.get("StaticOptions") or []]
            for i, spec in self.specs.items()
        }

    @staticmethod
    def slots(hero):
        return hero.get("Orb1"), hero.get("Orb2")

    def details(self, spec):
        return {"bonuses": self.bonuses[spec["Id"]]}
