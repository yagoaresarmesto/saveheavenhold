# SPDX-License-Identifier: Apache-2.0
"""Applying a populated native empty slot creates and selects an owned team."""

import copy
import json
import sqlite3
import unittest

from guardian_tales.accounts.snapshots import CLIENT, preserved_read
from guardian_tales.modes import arena_practice, deathmatch_practice, multiplayer_rosters
from guardian_tales.modes.guild import scarecrow
from guardian_tales.modes.guild.raid_static import compress, digest, source_tables
from guardian_tales.teams.presets import MAX_REVISION, current_group
from tests.account.test_snapshots import request
from tests.teams.test_preset_edit import PresetFixture


class PresetCreateTests(PresetFixture, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.catalog = self.references / "orbital_preset_catalog.json"
        self.catalog.write_text(json.dumps({"client": CLIENT, "count": 5}))

    def new_body(self, ident=403, selected=True):
        body = self.body(selected=selected)
        body["PartyPreset"].update(Id=ident, Name="New team", Order=999)
        return body

    def test_matching_static_data_expands_native_slots_and_preset_writes_to_fifteen(self):
        reorder = "/preset/reorder-preset"
        legacy_order = {"PresetType": 4, "Order": [0, 1, 0, 0, 0]}
        previous = self.call(legacy_order, reorder, sequence=40)
        self.reject_without_writes(self.new_body(414))

        counts = [2, 6, 1, 5, 6, 30, 30]
        constants = {
            "PresetCountS3": counts,
            "PresetCountS4": [20, 100, 15, 5, 1],
            "ChangeNickCost": 1,
        }
        contents = {"constants": json.dumps(constants), "__checksum__": "stock"}
        source = compress(
            "".join(f"{k}\n{v}\n7\n{digest(v.encode())}\n" for k, v in contents.items()).encode()
        )
        path = self.references / "static_data_get.bin"
        path.write_bytes(source)

        tables = source_tables(self.session.handle(request("/static-data/get", {})).body)
        expected = dict(constants, PresetCountS3=[2, 6, 1, 15, 6, 30, 30], ChangeNickCost=0)
        self.assertEqual(json.loads(tables["constants"][1]), expected)
        self.assertGreater(tables["constants"][2], 8)
        checksum = tables["__checksum__"][1]
        self.assertFalse(self.call({"Checksum": "stock"}, "/static-data/check-update")["UpToDate"])
        self.assertTrue(self.call({"Checksum": checksum}, "/static-data/check-update")["UpToDate"])
        self.assertEqual(self.call(legacy_order, reorder, sequence=40), previous)
        self.reject_without_writes(legacy_order, reorder)
        self.reject_without_writes(self.new_body(415))

        source_presets = current_group(self.db)["Presets"]
        applied = self.call(self.new_body(414))
        self.assertEqual(applied["User"]["SelectedPresetId"]["InfiniteTower"], 414)
        self.assertEqual(applied["UserPartyPreset2"]["Presets"][:-1], source_presets)
        self.assertEqual(
            self.call({"floor": 1, "presetId": 414}, "/tower-infinity/start-stage"), {}
        )
        order = [0] * 15
        order[1], order[2] = 1, 2
        after = self.call({"PresetType": 4, "Order": order}, reorder, sequence=41)
        self.assertEqual(after["UserPartyPreset2"]["Presets"][-1]["Order"], 0)
        self.assertEqual(after["UserPartyPreset2"]["Presets"][0], source_presets[0])

        self.db.close()
        self.db = sqlite3.connect(self.state / "server.sqlite3")
        self.open_session(True)
        self.assertEqual(current_group(self.db), after["UserPartyPreset2"])
        self.assertEqual(
            self.store.account.profile()["User"]["SelectedPresetId"]["InfiniteTower"], 414
        )
        self.assertEqual(path.read_bytes(), source)
        self.assertEqual(json.loads(self.catalog.read_bytes())["count"], 5)

    def test_apply_creates_one_team_and_changes_only_selection_and_revisions(self):
        before = self.store.account.profile()
        seed = self.db.execute("SELECT startup_reads FROM imported_account").fetchone()[0]
        source = self.source.read_bytes()
        body = self.new_body()
        response = self.call(body)
        expected = copy.deepcopy(before)
        expected["User"]["SelectedPresetId"]["InfiniteTower"] = 403
        expected["User"]["Cas"] += 1
        group = current_group(self.db)
        self.assertEqual(self.store.account.profile(), expected)
        self.assertEqual(
            response,
            {
                "UserPartyPreset2": group,
                "User": {key: expected["User"][key] for key in ("Id", "Cas", "SelectedPresetId")},
            },
        )
        self.assertEqual(group["Presets"][:3], self.initial_group["Presets"])
        self.assertEqual(group["Cas"], self.initial_group["Cas"] + 1)
        self.assertEqual(group["Presets"][3]["Order"], 3)
        self.assertEqual(
            group["Presets"][3]["Characters"], self.initial_group["Presets"][2]["Characters"]
        )
        self.assertEqual(preserved_read(self.db, "/preset/get-presets")["UserPartyPreset2"], group)
        self.assertEqual(
            self.db.execute("SELECT startup_reads FROM imported_account").fetchone()[0], seed
        )
        self.assertEqual(self.source.read_bytes(), source)
        self.assertEqual(
            self.call({"floor": 1, "presetId": 403}, "/tower-infinity/start-stage"), {}
        )

    def test_empty_new_team_requires_nonselected_save_and_preserves_profile(self):
        body = self.new_body()
        body["PartyPreset"]["Characters"] = []
        self.reject_without_writes(body)
        profile = self.store.account.profile()
        body["SetSelected"] = False
        self.call(body)
        self.assertEqual(self.store.account.profile(), profile)
        self.assertEqual(current_group(self.db)["Presets"][-1]["Characters"], [])
        self.reject_without_writes({"PresetId": 403}, "/preset/set-selected-preset")

    def test_raid_create_edit_apply_and_replay_preserve_other_teams(self):
        self.catalog.unlink()
        profile = self.store.account.profile()
        profile["User"]["SelectedPresetId"]["GuildRaidAndConquest"] = 0
        with self.db:
            self.db.execute("UPDATE local_account SET profile=? WHERE id=1", (json.dumps(profile),))

        first = self.new_body(700, selected=False)
        self.call(first)
        self.assertEqual(self.store.account.profile(), profile)
        last = self.new_body(729, selected=True)
        response = self.call(last, sequence=32)
        expected = copy.deepcopy(profile)
        expected["User"]["SelectedPresetId"]["GuildRaidAndConquest"] = 729
        expected["User"]["Cas"] += 1
        self.assertEqual(self.store.account.profile(), expected)
        self.assertEqual(response["User"]["SelectedPresetId"], expected["User"]["SelectedPresetId"])
        group = response["UserPartyPreset2"]
        self.assertEqual(group["Presets"][:-2], self.initial_group["Presets"])
        self.assertEqual(
            [(r["Id"], r["Order"]) for r in group["Presets"][-2:]], [(700, 0), (729, 1)]
        )

        edited = self.body(729)
        edited["PartyPreset"]["Name"] = "Updated raid team"
        self.call(edited, sequence=33)
        self.db.close()
        self.db = sqlite3.connect(self.state / "server.sqlite3")
        self.open_session(True)
        before_retry = list(self.db.iterdump())
        replay = self.call(last, sequence=32)
        self.assertEqual(list(self.db.iterdump()), before_retry)
        saved = self.call(None, "/preset/get-presets")["UserPartyPreset2"]
        self.assertEqual(replay["UserPartyPreset2"], saved)
        self.assertEqual(saved["Presets"][-1]["Name"], "Updated raid team")
        self.assertEqual(saved["Cas"], self.initial_group["Cas"] + 3)
        self.assertEqual(self.store.account.profile(), expected)

        for ident, mode in ((800, "SingleRaid"), (1300, "GuildPunchKing")):
            with self.subTest(preset_id=ident):
                result = self.call(self.new_body(ident), sequence=ident)
                selected = result["User"]["SelectedPresetId"]
                self.assertEqual(selected[mode], ident)
                self.assertEqual(selected["GuildRaidAndConquest"], 729)

    def test_existing_raid_and_orbital_teams_beyond_creation_limits_remain_usable(self):
        profile = self.store.account.profile()
        selected = profile["User"]["SelectedPresetId"]
        selected["GuildRaidAndConquest"] = 0
        group = current_group(self.db)
        for ident in (415, 730):
            group["Presets"].append(dict(group["Presets"][-1], Id=ident, Order=ident % 100))
        with self.db:
            self.db.execute("UPDATE local_account SET profile=?", (json.dumps(profile),))
            self.db.execute("INSERT INTO party_preset_state VALUES(1,?)", (json.dumps(group),))

        for ident, mode in ((415, "InfiniteTower"), (730, "GuildRaidAndConquest")):
            with self.subTest(preset_id=ident):
                body = self.body(ident)
                body["PartyPreset"]["Name"] = f"Updated team {ident}"
                self.call(body, sequence=ident)
                reply = self.call({"PresetId": ident}, "/preset/set-selected-preset", ident + 1)
                selected[mode] = ident
                self.assertEqual(reply["User"]["SelectedPresetId"], selected)
                self.reject_without_writes(self.new_body(ident + 1))

        self.open_session(True)
        saved = self.call(None, "/preset/get-presets")["UserPartyPreset2"]
        self.assertEqual(saved["Presets"][:-2], self.initial_group["Presets"])
        self.assertEqual(
            [row["Name"] for row in saved["Presets"][-2:]], ["Updated team 415", "Updated team 730"]
        )
        self.assertEqual(self.store.account.profile()["User"]["SelectedPresetId"], selected)

    def test_new_raid_preset_enforces_slot_order_and_ownership(self):
        for ident in (699, 730, 799, 810, 1307):
            with self.subTest(preset_id=ident):
                self.reject_without_writes(self.new_body(ident))
        body = self.new_body(705, selected=False)
        body["PartyPreset"]["Order"] = 0
        self.reject_without_writes(body)
        body["PartyPreset"]["Order"] = 999
        body["PartyPreset"]["Characters"][0]["Relic"] = 999
        self.reject_without_writes(body)

    def test_first_single_raid_and_dka_slots_select_their_own_modes(self):
        selected = self.store.account.profile()["User"]["SelectedPresetId"].copy()
        for ident, mode in ((800, "SingleRaid"), (1300, "GuildPunchKing")):
            with self.subTest(preset_id=ident):
                response = self.call(self.new_body(ident), sequence=ident)
                selected[mode] = ident
                self.assertEqual(response["User"]["SelectedPresetId"], selected)
                self.assertEqual(response["UserPartyPreset2"]["Presets"][-1]["Id"], ident)

    def test_rift_teams_round_trip_without_changing_other_modes(self):
        profile = self.store.account.profile()
        selected = profile["User"]["SelectedPresetId"]
        selected["EventRift"] = 300
        with self.db:
            self.db.execute("UPDATE local_account SET profile=? WHERE id=1", (json.dumps(profile),))
        first = self.new_body(100)
        saved = self.call(first)
        self.assertEqual(saved["User"]["SelectedPresetId"], dict(selected, Rift=100))
        edit = self.body(101)
        edit["PartyPreset"]["Name"] = "Resources"
        self.call(edit, sequence=32)
        chosen = self.call({"PresetId": 101}, "/preset/set-selected-preset", 33)
        self.assertEqual(chosen["User"]["SelectedPresetId"], selected)
        order = {"PresetType": 1, "Order": [0, 1]}
        result = self.call(order, "/preset/reorder-preset", 34)["UserPartyPreset2"]
        expected = saved["UserPartyPreset2"]["Presets"]
        expected[0].update(Name="Resources", Order=1)
        expected[-1]["Order"] = 0
        self.assertEqual(result["Presets"], expected)
        self.open_session(True)
        typed = self.call({"PresetType": 1}, "/preset/get-presets-from-type", 35)
        self.assertEqual(typed["UserPartyPreset2"], result)
        self.assertEqual(self.call(first)["UserPartyPreset2"], result)
        for ident, remaining in ((100, 101), (101, 0)):
            deleted = self.call({"PresetId": ident}, "/preset/delete-preset", ident)
            self.assertEqual(deleted["User"]["SelectedPresetId"], dict(selected, Rift=remaining))
        self.assertEqual(deleted["UserPartyPreset2"]["Presets"], self.initial_group["Presets"][1:])

    def test_event_teams_do_not_replace_rift_or_multi_party_expedition(self):
        profile = self.store.account.profile()
        user = profile["User"]
        user["SelectedPresetId"]["Expedition"] = 901
        user["Characters"].extend(
            dict(user["Characters"][0], Id=i, CharacterId=100 + i) for i in (2, 3, 4)
        )
        with self.db:
            self.db.execute("UPDATE local_account SET profile=?", (json.dumps(profile),))
        before = self.call(None, "/preset/get-presets", 20)
        team = self.new_body(300)
        team["PartyPreset"]["Characters"].extend({"Id": i} for i in (2, 3, 4))
        self.call(team, sequence=21)
        self.reject_without_writes(self.new_body(301))
        self.reject_without_writes(self.new_body(1904))
        self.reject_without_writes(dict(team, PartyPreset=dict(team["PartyPreset"], Id=1900)))
        self.call({"PresetType": 3, "Order": [0]}, "/preset/reorder-preset", 22)
        for ident in range(1900, 1904):
            single = self.new_body(ident, selected=False)
            single["PartyPreset"]["Characters"].extend([{"Id": 2}, {"Id": 3}])
            self.call(single, sequence=ident)
        self.call({"PresetId": 1903}, "/preset/set-selected-preset", 23)
        self.call({"PresetType": 19, "Order": [3, 1, 2, 0]}, "/preset/reorder-preset", 24)
        self.open_session(True)
        selected = dict(user["SelectedPresetId"], EventRift=300, UnexploredExpedition=1903)
        self.assertEqual(self.store.account.profile()["User"]["SelectedPresetId"], selected)
        saved = self.call(None, "/preset/get-presets", 25)
        self.assertEqual(saved, dict(before, UserPartyPreset2=saved["UserPartyPreset2"]))
        rows = saved["UserPartyPreset2"]["Presets"]
        self.assertEqual(rows[:-5], self.initial_group["Presets"])
        self.assertEqual([r["Order"] for r in rows[-5:]], [0, 3, 1, 2, 0])
        for ident, field in ((300, "EventRift"), (1903, "UnexploredExpedition")):
            deleted = self.call({"PresetId": ident}, "/preset/delete-preset", ident + 50)
            selected[field] = 0
            self.assertEqual(deleted["User"]["SelectedPresetId"], selected)
            self.assertNotIn(ident, [r["Id"] for r in deleted["UserPartyPreset2"]["Presets"]])

    def test_practice_teams_are_independent_across_reorder_reconnect_and_delete(self):
        profile = self.store.account.profile()
        heroes = profile["User"]["Characters"]
        heroes.extend(dict(heroes[0], Id=i, CharacterId=100 + i) for i in (2, 3, 4))
        with self.db:
            self.db.execute("UPDATE local_account SET profile=?", (json.dumps(profile),))
        selected = profile["User"]["SelectedPresetId"]
        for base, count, field, size in (
            (1000, 4, "Arena", 3),
            (1100, 4, "DeathMatch", 3),
            (1600, 6, "ScareCrow", 4),
            (600, 30, "ColosseumAttack", 4),
        ):
            with self.subTest(field=field):
                last = base + count - 1
                self.reject_without_writes(self.new_body(last + 1))
                first = self.new_body(base)
                members = first["PartyPreset"]["Characters"]
                members.extend({"Id": i} for i in (2, 3, 4))
                if size == 3:
                    self.reject_without_writes(first)
                    members.pop()
                self.call(first, sequence=base)
                self.call(self.new_body(last, selected=False), sequence=base + 1)
                self.call({"PresetId": last}, "/preset/set-selected-preset", base + 2)
                edit = self.body(base, selected=True)
                edit["PartyPreset"]["Characters"].reverse()
                self.call(edit, sequence=base + 3)
                order = {"PresetType": base // 100, "Order": [1] + [0] * (count - 1)}
                saved = self.call(order, "/preset/reorder-preset", base + 4)["UserPartyPreset2"]
                self.assertEqual([r["Order"] for r in saved["Presets"][-2:]], [1, 0])
                self.open_session(True)
                self.assertEqual(self.call(first, sequence=base)["UserPartyPreset2"], saved)
                current = self.store.account.profile()
                selected[field] = base
                self.assertEqual(current["User"]["SelectedPresetId"], selected)
                account = self.store.account
                if size == 3:
                    mode = arena_practice if base == 1000 else deathmatch_practice
                    party = multiplayer_rosters.host_party(current, mode.selected(account, current))
                elif base == 1600:
                    party = scarecrow.battle_user(account, current, base)
                else:
                    continue
                self.assertEqual(party["Party"]["Characters"], list(range(size, 0, -1)))
                self.assertEqual(party["Characters"][-1]["Weapon1"], 1)

        for base, field in (
            (1000, "Arena"),
            (1100, "DeathMatch"),
            (1600, "ScareCrow"),
            (600, "ColosseumAttack"),
        ):
            deleted = self.call({"PresetId": base}, "/preset/delete-preset", base + 5)
            selected[field] = 0
            self.assertEqual(deleted["User"]["SelectedPresetId"], selected)
            self.assertNotIn(base, [r["Id"] for r in deleted["UserPartyPreset2"]["Presets"]])
        self.assertEqual(self.store.account.profile()["User"]["Characters"], heroes)

    def test_rift_slots_reject_invalid_teams_and_orders_without_writes(self):
        self.reject_without_writes(self.new_body(102))
        invalid = self.new_body(100)
        invalid["PartyPreset"]["Characters"][0]["Weapon1"] = 999
        self.reject_without_writes(invalid)
        for order in ([0], [0, 0, 0], [0, 1]):
            self.reject_without_writes({"PresetType": 1, "Order": order}, "/preset/reorder-preset")

    def test_rift_allows_the_first_team_after_the_prologue_without_an_import(self):
        body = self.new_body(100)
        profile = self.store.account.profile()
        del profile["User"]["SelectedPresetId"]["Rift"]
        with self.db:
            self.db.execute("UPDATE local_account SET profile=? WHERE id=1", (json.dumps(profile),))
            self.db.execute("DELETE FROM imported_account")
        self.reject_without_writes(body)
        with self.db:
            self.db.execute("INSERT INTO prologue_selection VALUES(1, 'Test', '{}')")
        saved = self.call(body)
        self.assertEqual(saved["User"]["SelectedPresetId"]["Rift"], 100)
        self.assertEqual([p["Id"] for p in saved["UserPartyPreset2"]["Presets"]], [100])

    def test_tower_slots_save_select_reorder_reconnect_and_delete_independently(self):
        self.catalog.unlink()
        selected = self.store.account.profile()["User"]["SelectedPresetId"].copy()
        first = self.new_body(500)
        saved = self.call(first)
        self.assertEqual(saved["User"]["SelectedPresetId"], dict(selected, Tower=500))
        for ident in range(501, 506):
            self.call(self.new_body(ident, selected=False), sequence=ident)

        edit = self.body(505)
        edit["PartyPreset"]["Name"] = "Tower team"
        self.call(edit, sequence=40)
        applied = self.call({"PresetId": 505}, "/preset/set-selected-preset", 41)
        self.assertEqual(applied["User"]["SelectedPresetId"], dict(selected, Tower=505))
        order = {"PresetType": 5, "Order": [5, 4, 3, 2, 1, 0]}
        result = self.call(order, "/preset/reorder-preset", 42)["UserPartyPreset2"]
        self.assertEqual(result["Presets"][:3], self.initial_group["Presets"])
        self.assertEqual([p["Order"] for p in result["Presets"][3:]], order["Order"])
        self.assertEqual(result["Presets"][-1]["Name"], "Tower team")
        self.assertEqual(self.call(first)["UserPartyPreset2"], result)

        self.db.close()
        self.db = sqlite3.connect(self.state / "server.sqlite3")
        self.open_session(True)
        typed = self.call({"PresetType": 5}, "/preset/get-presets-from-type", 43)
        self.assertEqual(typed["UserPartyPreset2"], result)
        for ident, expected in ((500, 505), (505, 0)):
            deleted = self.call({"PresetId": ident}, "/preset/delete-preset", sequence=ident + 20)
            self.assertEqual(deleted["User"]["SelectedPresetId"], dict(selected, Tower=expected))
            self.assertNotIn(ident, [p["Id"] for p in deleted["UserPartyPreset2"]["Presets"]])

    def test_tower_without_imported_presets_can_start_after_the_prologue(self):
        body = self.new_body(505, selected=False)
        with self.db:
            self.db.execute("DELETE FROM imported_account")
        self.reject_without_writes(body)
        with self.db:
            self.db.execute("INSERT INTO prologue_selection VALUES(1, 'Test', '{}')")
        saved = self.call(body)
        self.assertEqual([p["Id"] for p in saved["UserPartyPreset2"]["Presets"]], [505])
        selected = self.call({"PresetId": 505}, "/preset/set-selected-preset", 32)
        self.assertEqual(selected["User"]["SelectedPresetId"]["Tower"], 505)
        self.call({"PresetType": 5, "Order": [0] * 6}, "/preset/reorder-preset", 33)
        deleted = self.call({"PresetId": 505}, "/preset/delete-preset", 34)
        self.assertEqual(deleted["UserPartyPreset2"]["Presets"], [])

    def test_tower_slot_limits_and_ownership_reject_without_writes(self):
        self.reject_without_writes(self.new_body(506))
        invalid = self.new_body(500)
        invalid["PartyPreset"]["Characters"][0]["Relic"] = 999
        self.reject_without_writes(invalid)
        self.call(self.new_body(500), sequence=50)
        for route in ("/preset/set-selected-preset", "/preset/delete-preset"):
            self.reject_without_writes({"PresetId": 506}, route)
        self.reject_without_writes({"PresetType": 5, "Order": [0] * 7}, "/preset/reorder-preset")

    def test_catalog_is_needed_only_for_new_slots_and_not_receipt_replays(self):
        body = self.new_body()
        self.catalog.unlink()
        self.reject_without_writes(body)
        edit = self.body()
        edit["PartyPreset"]["Name"] = "Existing"
        self.call(edit, sequence=30)
        self.catalog.write_text(json.dumps({"client": CLIENT, "count": 5}))
        self.call(body)
        self.catalog.unlink()
        before = list(self.db.iterdump())
        self.call(body)
        self.assertEqual(list(self.db.iterdump()), before)

    def test_invalid_catalogs_slots_and_native_empty_order_reject_atomically(self):
        for value in (
            {},
            {"client": {}, "count": 5},
            {"client": CLIENT, "count": True},
            {"client": CLIENT, "count": 0},
            {"client": CLIENT, "count": 101},
            {"client": CLIENT, "count": 5, "extra": 1},
        ):
            self.catalog.write_text(json.dumps(value))
            self.reject_without_writes(self.new_body())
        self.catalog.write_text(" " * 4097)
        self.reject_without_writes(self.new_body())
        self.catalog.write_text(json.dumps({"client": CLIENT, "count": 5}))
        for ident, order in ((405, 999), (499, 999), (403, 0), (403, True), (403, None)):
            body = self.new_body(ident)
            body["PartyPreset"]["Order"] = order
            self.reject_without_writes(body)

    def test_new_slot_rejects_foreign_repeated_or_injected_characters_and_gear(self):
        for characters in (
            [{"Id": 999}],
            [{"Id": 1, "Weapon1": 999}],
            [{"Id": 1, "Level": 99}],
            [{"Id": 1}] * 2,
            [{"Id": 1}] * 5,
        ):
            body = self.new_body()
            body["PartyPreset"]["Characters"] = characters
            self.reject_without_writes(body)

    def test_old_save_and_delete_replays_do_not_recreate_or_remove_new_incarnation(self):
        body = self.new_body()
        self.call(body)
        self.call({"PresetId": 403}, "/preset/delete-preset", 32)
        before = list(self.db.iterdump())
        response = self.call(body)
        self.assertNotIn(403, [p["Id"] for p in response["UserPartyPreset2"]["Presets"]])
        self.assertEqual(list(self.db.iterdump()), before)
        recreated = copy.deepcopy(body)
        recreated["PartyPreset"]["Name"] = "Recreated"
        self.call(recreated, sequence=33)
        self.call({"PresetId": 401}, "/preset/set-selected-preset", 34)
        before = list(self.db.iterdump())
        response = self.call({"PresetId": 403}, "/preset/delete-preset", 32)
        self.assertEqual(response["UserPartyPreset2"]["Presets"][-1]["Name"], "Recreated")
        self.assertEqual(response["User"]["SelectedPresetId"]["InfiniteTower"], 401)
        self.call(body)
        self.assertEqual(list(self.db.iterdump()), before)
        self.reject_without_writes(recreated)

    def test_reopen_reconnect_and_new_login_keep_creation_receipts(self):
        body = self.new_body()
        self.call(body)
        self.db.close()
        self.db = sqlite3.connect(self.state / "server.sqlite3")
        self.open_session(True)
        before = list(self.db.iterdump())
        self.call(body)
        self.assertEqual(list(self.db.iterdump()), before)
        self.open_session(False)
        # A new operation edits an existing team, so it must retain saved order.
        self.reject_without_writes(body)
        current = self.body(403, selected=True)
        self.call(current)
        self.assertEqual(current_group(self.db)["Cas"], 8)

    def test_invalid_saved_order_ambiguous_ids_and_revision_limits_reject(self):
        for mutate in (
            lambda group: group["Presets"][1].update(Order=999),
            lambda group: group["Presets"].append(copy.deepcopy(group["Presets"][1])),
            lambda group: group.update(Cas=MAX_REVISION),
        ):
            group = copy.deepcopy(self.initial_group)
            mutate(group)
            with self.db:
                self.db.execute(
                    "INSERT OR REPLACE INTO party_preset_state VALUES(1,?)", (json.dumps(group),)
                )
            self.reject_without_writes(self.new_body())
        with self.db:
            self.db.execute("DELETE FROM party_preset_state")
        profile = self.store.account.profile()
        profile["User"]["Cas"] = MAX_REVISION
        with self.db:
            self.db.execute("UPDATE local_account SET profile=?", (json.dumps(profile),))
        self.reject_without_writes(self.new_body())

    def test_failed_receipt_rolls_back_new_definition_and_selection(self):
        self.db.execute(
            "CREATE TRIGGER fail_create BEFORE INSERT ON preset_edit_requests BEGIN SELECT RAISE(ABORT,'synthetic failure'); END"
        )
        self.db.commit()
        before = list(self.db.iterdump())
        with self.assertRaises(sqlite3.DatabaseError):
            self.call(self.new_body())
        self.assertEqual(list(self.db.iterdump()), before)

    def test_creation_requires_authentication_and_existing_order_cannot_be_changed(self):
        from guardian_tales.runtime.bootstrap import BootstrapSession

        self.session = BootstrapSession(self.store)
        self.reject_without_writes(self.new_body())
        self.open_session()
        body = self.body()
        body["PartyPreset"]["Order"] = 999
        self.reject_without_writes(body)
