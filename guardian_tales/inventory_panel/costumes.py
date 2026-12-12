# SPDX-License-Identifier: Apache-2.0
"""Hero, equipment and illustration costumes stored as owned inventory copies."""

from .collectibles import CollectibleInventory

WEAPON_NAMES = {
    "onehandsword": "One-Handed Sword",
    "twohandsword": "Two-Handed Sword",
    "assaultrifle": "Rifle",
}


class CostumeInventory(CollectibleInventory):
    def __init__(self, database, catalog):
        super().__init__(database, catalog, {"costume", "equipcostume", "supercostume"}, "costumes")

    @staticmethod
    def slots(hero):
        return hero.get("Costume"), *(hero.get("EquipCostumes") or {}).values()

    def details(self, spec):
        if spec["Type"] == "equipcostume":
            weapon = spec.get("TargetWeaponType", "")
            targets = [WEAPON_NAMES.get(weapon, weapon.title())] if weapon else []
        else:
            targets = [self.hero_name(i) for i in spec.get("TargetCharacterIds") or []]
        return {"kind": spec["Type"], "targets": targets}
