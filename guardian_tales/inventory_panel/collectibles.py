# SPDX-License-Identifier: Apache-2.0
"""Unique collectibles in the miscellaneous inventory, grouped by native item type."""

from datetime import datetime, timezone

from guardian_tales.administration.admin_test_items import save_profile
from guardian_tales.content.release import available_in_client
from guardian_tales.rewards.challenges import allocate_reward_item
from guardian_tales.settlement.village import MAX_REVISION, integer

from .game_save import GameSaveEditor


class CollectibleInventory(GameSaveEditor):
    def __init__(self, database, catalog, kinds, key):
        super().__init__(database)
        self.catalog = catalog
        self.key = key
        self.version = tuple(map(int, catalog.refs.client["version"].split(".")))
        self.specs = {
            i: spec
            for i, spec in catalog.specs.items()
            if spec.get("Type") in kinds and spec.get("SortingNumber") != -1
        }

    def available(self):
        now = datetime.now(timezone.utc)
        return {i for i, spec in self.specs.items() if available_in_client(spec, self.version, now)}

    def hero_name(self, ident):
        return self.catalog.equipment.hero_names.get(ident, f"Hero {ident}")

    def info(self):
        with self.reader() as db:
            user = self.profile(db)["User"]
        holders = {
            copy: hero["CharacterId"]
            for hero in user["Characters"]
            for copy in self.slots(hero)
            if copy
        }
        # Equipped slots reference individual inventory copies, not catalog IDs.
        owned = {}
        for item in user["ItemMiscs"]:
            ident = item["ItemId"]
            if ident in self.specs:
                owned.setdefault(ident, None)
                if item["Id"] in holders:
                    owned[ident] = holders[item["Id"]]
        entries = []
        for ident in sorted(self.available()):
            spec = self.specs[ident]
            fallback = spec["Name"].removeprefix("orb_").replace("_", " ").title()
            hero = owned.get(ident)
            entries.append(
                dict(
                    spec=ident,
                    name=self.catalog.names.get(ident) or fallback,
                    owned=ident in owned,
                    hero=hero,
                    heroName=self.hero_name(hero) if hero else None,
                    **self.details(spec),
                )
            )
        return {self.key: entries, "version": self.inventory_version(user), **self.status()}

    def apply_locked(self, db, body):
        if not isinstance(body, dict) or body.keys() != {"version", "specs"}:
            raise ValueError("Select the missing items to add.")
        ids = body["specs"]
        if not isinstance(ids, list) or not ids or not all(integer(i, minimum=1) for i in ids):
            raise ValueError("Choose a missing item.")
        selected = set(ids)
        available = self.available()
        if len(selected) != len(ids) or not selected <= available:
            raise ValueError("Choose distinct items from the current catalog.")
        profile = self.profile(db)
        user = profile["User"]
        if body["version"] != self.inventory_version(user):
            return 409, {"error": "The inventory changed. Review your selection and try again."}
        kind = self.specs[ids[0]]["Type"]
        missing = {i for i in available if self.specs[i]["Type"] == kind}
        missing.difference_update(item["ItemId"] for item in user["ItemMiscs"])
        if not selected <= missing or (len(ids) > 1 and selected != missing):
            raise ValueError("Choose one missing item or all missing items of one type.")
        if user["Cas"] == MAX_REVISION:
            raise ValueError("The save revision has reached its limit.")
        for ident in ids:
            user["ItemMiscs"].append(allocate_reward_item(user, ident))
        save_profile(db, profile)
        return 200, {"added": len(ids), "version": self.inventory_version(user)}
