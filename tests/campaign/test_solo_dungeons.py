# SPDX-License-Identifier: Apache-2.0
"""Solo stage protocol through the signed-in packet dispatcher."""

import json
import sqlite3
import tempfile
import unittest
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from guardian_tales.content.native_rows import binary_rows, pack_rows
from guardian_tales.modes import tower_boss, tower_levels, tower_trial
from guardian_tales.modes.expedition import unexplored
from guardian_tales.modes.guild.raid_static import compress, digest, record_bytes, source_tables
from guardian_tales.runtime.bootstrap import BootstrapSession, GuestStore, read_json_body
from guardian_tales.runtime.packet_reader import parse_packet
from guardian_tales.runtime.protocol import PacketError, encode_packet
from guardian_tales.web_panel.towers import boss_art
from tests.account.test_snapshots import request, synthetic_snapshot


def write_tables(root, tables):
    lines = []
    for name, value in tables.items():
        raw = value if name.endswith("-bin") else json.dumps(value)
        lines.extend([name, raw, "1", digest(record_bytes(name, raw))])
    (root / "static_data_get.bin").write_bytes(compress(("\n".join(lines) + "\n").encode()))


def prepare_boss_tower(root):
    floor = dict(
        Id=202010040,
        StageNo=40,
        Event=["Tower"],
        StandardLevel={"Default": 53},
        Tilemap={"Default": "tower_boss_6"},
    )
    other = dict(floor, Id=202010050, StageNo=50, Tilemap={"Default": "tower_boss_9"})
    monsters = [
        dict(Id=100142, Name="bad_fairy", Class="original", Hp=1),
        dict(Id=104966, Name="boss_calypso", Class="monster_boss_calypso", Hp=2),
        dict(
            Id=104505,
            Name="boss_plaguedoctor_phasethree",
            Class="monster_boss_plague_doctor_phase3",
            Hp=3,
        ),
    ]
    rows = [(m["Id"], i + 100, json.dumps(m).encode()) for i, m in enumerate(monsters)]
    write_tables(
        root,
        {
            "stages": [floor, other],
            "monsters": monsters,
            "monsters-bin": pack_rows(rows),
            "__checksum__": "stock",
        },
    )
    return floor, other, monsters, rows


class SoloDungeonTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        rows = [
            {
                "Id": 202010000 + n,
                "StageNo": n,
                "Event": ["Tower"],
                "Rewards": {"Default": [{"ItemId": 70001, "Amount": 10}]},
            }
            for n in range(1, 4)
        ]
        rows.append({"Id": 290020001, "StageNo": 1, "Event": ["Tower"], "Rewards": {"Default": []}})

        def drop(ident, amount):
            return {
                "CandidateSet": [
                    {"Items": [{"Probability": 1, "Item": {"ItemId": ident, "Amount": amount}}]}
                ]
            }

        first = dict(
            Id=404011009,
            ChapterId=401,
            Event=["Rift"],
            Tilemap={"Default": "new_rift_1"},
            OrderId=1,
            IsOpened=True,
            StageNo=9,
            Stamina=10,
            RewardType="Gold",
            BoostMultiplier=3,
            ClearTime=[{"Rank": "Gold", "Time": 120}, {"Rank": "Silver", "Time": 180}],
            BossRewards_Gold=drop(70001, 25),
            BossRewards_Silver=drop(70001, 12),
        )
        rows += [
            first,
            dict(first, Id=404011019, OrderId=2, IsOpened=False),
            dict(first, Id=404201085, ChapterId=420, Stamina=0),
            dict(
                first,
                Id=404110020,
                ChapterId=411,
                RewardType="EvolveNone",
                EvolveRewards_Gold=drop(91101, 1),
            ),
            dict(first, Id=620010019, ChapterId=1, EventRiftType="Normal", Stamina=0),
        ]
        tables = {
            "tower2": {
                "Towers": [{"ChapterId": 201, "Floors": 3}],
                "HeroTowers": [
                    {
                        "ChapterId": 2,
                        "TotalFloor": {"Default": 1},
                        "VersionFrom": {"KakaoGlobal": "v9.99"},
                    }
                ],
            },
            "stages": rows,
            "items": [
                {"Id": 70001, "Type": "goods"},
                {"Id": 110008, "Type": "ticket"},
                {"Id": 80315, "Type": "evolve_stone", "EvolveGroup": 101},
                {"Id": 80335, "Type": "evolve_stone", "EvolveGroup": 101},
                {"Id": 80001, "Type": "evolve_stone", "EvolveGroup": 1},
                {
                    "Id": 91101,
                    "Name": "evolve_stone_box_group_none",
                    "BoxType": "EvolveStone",
                    "EvolveGroups": [101],
                    "MinCount": 1,
                    "MaxCount": 1,
                },
            ],
            "counter": {
                "PlayCounter": [
                    {"Id": 10, "PlayLimit": 3},
                    {
                        "Id": 4,
                        "PlayLimit": 1,
                        "RefillAmount": 1,
                        "RefillLimit": 1,
                        "RefillCost": [300],
                        "RefillTicketId": 110017,
                        "RefillTicketAmount": 1,
                    },
                ]
            },
            "constants": {"PaidGoldDungeonTicketPrice": 100, "GemsForStageClearGrade": 50},
            "guardianlevel": {"Constants": {"MaxSweepCount": 50}},
            "s3liveevents": {
                "LiveEvents": [{"Id": 1, "EventRiftClearDrop": {"620010019": [280, 190]}}]
            },
        }
        self.write_tables(tables)
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.store = GuestStore(self.db, self.root)
        self.session = BootstrapSession(self.store)
        profile = synthetic_snapshot()["profile"]
        for asset in profile["User"]["Assets"]:
            if asset["Id"] == 70006:
                asset["Amount"] = 60
            elif asset["Id"] == 70003:
                asset["Amount"] = 1000
        profile["UserEvent"]["LiveEvents"]["1"] = {
            "Id": 1,
            "RiftTicket": {"Type": 4, "PlayCount": 0, "RefillCount": 0},
        }
        with self.db:
            self.db.execute(
                "INSERT INTO imported_account VALUES(1,?,?,?,?)", ("0" * 64, "test", "{}", "{}")
            )
            self.db.execute("UPDATE local_account SET profile=?", (json.dumps(profile),))
        self.seq = 0

    def write_tables(self, tables):
        write_tables(self.root, tables)

    def call(self, route, body=None, seq=None):
        self.seq += 1
        packet = request(route, body)
        packet["sequence_id"] = seq or self.seq
        return read_json_body(parse_packet(encode_packet(self.session.handle(packet))))

    def login(self):
        self.call("/auth/sign-in", {"AuthKind": 0, "AccessToken": "local", "Reconnect": False})

    def test_floor_40_gallery_matches_installed_combat_variants(self):
        floor = dict(
            Id=tower_boss.STAGE,
            StageNo=40,
            Event=["Tower"],
            StandardLevel={"Default": 53},
            Tilemap={"Default": "tower_boss_6"},
        )
        monsters = [dict(Id=tower_boss.SLOT, Name="bad_fairy", Class="original")]
        monsters.extend(
            dict(Id=i, Name=row[0], Class=row[1]) for i, row in tower_boss.OPTIONS.items()
        )

        def gallery():
            native = pack_rows(
                [(row["Id"], n, json.dumps(row).encode()) for n, row in enumerate(monsters)]
            )
            self.write_tables(
                {
                    "stages": [floor],
                    "monsters": monsters,
                    "monsters-bin": native,
                    "__checksum__": "stock",
                }
            )
            return tower_levels.state(self.store.references)["customBoss"]["choices"]

        choices = gallery()
        self.assertEqual(len(choices), 75)
        self.assertEqual(
            Counter(entry["category"] for entry in choices),
            {
                "Story": 26,
                "Tower": 22,
                "Hero Towers": 4,
                "Expedition": 10,
                "Special": 7,
                "Collabs": 6,
            },
        )
        self.assertEqual(len({(entry["name"], entry["phase"]) for entry in choices}), len(choices))
        self.assertEqual(
            set(boss_art._FRAMES) | set(boss_art._BUNDLES),
            set(tower_boss.OPTIONS) | {tower_boss.SLOT},
        )
        self.assertEqual([entry["id"] for entry in choices], list(tower_boss.OPTIONS))
        phases = {(entry["name"], entry["phase"]) for entry in choices if entry["phase"]}
        self.assertEqual(
            phases,
            {
                ("Plague Doctor", 1),
                ("Plague Doctor", 2),
                ("Plague Doctor", 3),
                ("Oberon", 1),
                ("Oberon", 2),
                ("Dark Magician Beth", 1),
                ("Dragon Beth", 2),
                ("Dragon Beth", 3),
                ("Hero Camilla", 2),
                ("Clara", 1),
                ("Clara", 2),
                ("Jungpa Master", 1),
                ("Jungpa Master", 2),
                ("Baku", 1),
                ("Baku", 2),
            },
        )
        # A reused numeric ID with a different combat class must not be selectable.
        monsters[-1]["Class"] = "different"
        self.assertNotIn(monsters[-1]["Id"], {entry["id"] for entry in gallery()})
        with self.assertRaises(ValueError):
            tower_levels.apply(
                self.store.references,
                dict(stage=tower_boss.STAGE, boss=monsters[-1]["Id"], revision=0),
            )

    def test_boss_previews_cache_skins_and_sheets_separately(self):
        cache = {}

        def render_once(path, variant, revision, render):
            key = (path, variant)
            if key not in cache:
                cache[key] = render()
            return cache[key]

        with (
            patch.object(boss_art, "cached_art", side_effect=render_once),
            patch.object(boss_art, "_render", side_effect=lambda path, skin, sheet: skin or sheet),
            patch.object(Path, "stat"),
        ):
            for ident, expected in (
                (101096, "boss_invader_dragon"),
                (101123, "boss_invader_dragon_main"),
                (104718, "boss_dreamer_phase1"),
                (104719, "boss_dreamer_phase2"),
                (104319, "boss_symptom_enhanced"),
                (103749, "qc_tanker_helmet"),
            ):
                self.assertEqual(boss_art.read(self.store.references, ident=ident), expected)

    def test_floor_40_discovers_only_matching_combat_records_and_applies_exact_variant(self):
        floor = dict(
            Id=tower_boss.STAGE,
            StageNo=40,
            Event=["Tower"],
            StandardLevel={"Default": 53},
            Tilemap={"Default": "tower_boss_6"},
        )
        base = dict(
            Id=300001,
            Name="shortstory_river_boss",
            Class="river_boss",
            Hp=2500,
            Atk=100,
            ElementalType="Nebula",
            DefaultWeapon1=7,
            SpineAssetName={"default": "river"},
        )
        monsters = [
            dict(Id=tower_boss.SLOT, Name="bad_fairy", Class="original"),
            base,
            dict(base, Id=300002, Name="shortstory_river_boss_hard", Hp=5000, ElementalType="Ice"),
            dict(base, Id=300003, Name="mirror_hero", Class="mirror_hero"),
            dict(base, Id=300004, Name="castle", Class="castle", DeathType="boss"),
            dict(base, Id=300005, Name="tower_hero_kamael", Class="tower_hero_kamael_myth"),
            dict(base, Id=300006, Name="boss_volcano_mana_phase_two"),
            dict(base, Id=300007, Name="guild_war_attack_boss_wisdom"),
            # Reusing Calypso's ID must not let a different boss through discovery.
            dict(base, Id=104966),
            dict(base, Id=310001, Name="boss_spawnmonster"),
            dict(base, Id=310002, Name="boss_invader_dragon_arm_L"),
            dict(base, Id=310003, Atk=0),
            dict(base, Id=310004, DefaultWeapon2=9999),
            dict(base, Id=310005, SpineAssetName={"default": "../invalid"}),
            dict(base, Id=310006, Class=None),
            dict(base, Id=310007, Name="villager", Class="villager"),
            dict(base, Id=310008, Name="boss_mismatched_binary"),
            dict(base, Id=310009, Name="boss_missing_binary"),
        ]
        rows = [
            (
                m["Id"],
                i + 1,
                json.dumps(m if m["Id"] != 310008 else dict(m, Class="other")).encode(),
            )
            for i, m in enumerate(monsters[:-1])
        ]
        self.write_tables(
            {
                "stages": [floor],
                "monsters": monsters,
                "items": [{"Id": 7}],
                "monsters-bin": pack_rows(rows),
                "__checksum__": "stock",
            }
        )
        refs = self.store.references
        config = tower_levels.state(refs)["customBoss"]
        choices = {entry["id"]: entry for entry in config["choices"]}
        self.assertEqual(set(choices), set(range(300001, 300008)))
        self.assertEqual(choices[300001]["family"], choices[300002]["family"])
        self.assertEqual(choices[300001]["category"], "Short Stories")
        self.assertEqual(choices[300001]["element"], "space")
        self.assertEqual(choices[300002]["element"], "water")
        self.assertEqual(choices[300003]["category"], "Mirror")
        self.assertEqual(choices[300005]["category"], "Hero Towers")
        self.assertEqual(choices[300006]["phase"], 2)
        self.assertEqual(choices[300007]["category"], "Guild Wars")
        edit = dict(stage=tower_boss.STAGE, revision=0)
        for ident in (104966, *range(310001, 310010)):
            with self.subTest(ident=ident), self.assertRaises(ValueError):
                tower_levels.apply(refs, dict(edit, boss=ident))
        tower_levels.apply(refs, dict(edit, boss=300002))
        self.assertEqual(tower_levels.state(refs)["customBoss"]["active"], 300002)
        tables = source_tables(self.session.handle(request("/static-data/get", {})).body)
        expected = dict(monsters[2], Id=tower_boss.SLOT, Name="bad_fairy")
        self.assertEqual(json.loads(tables["monsters"][1])[0], expected)
        self.assertEqual(json.loads(binary_rows(tables["monsters-bin"][1])[0][2]), expected)
        tower_levels.apply(refs, dict(edit, boss=0, revision=1))
        self.assertEqual(tower_levels.state(refs)["customBoss"]["active"], 0)

    def test_floor_40_rejects_mismatched_binary_slot_without_losing_saved_levels(self):
        floor, other, monsters, rows = prepare_boss_tower(self.root)
        refs = self.store.references
        tower_levels.apply(refs, dict(stage=floor["Id"], level=120, revision=0))
        settings = self.root / tower_levels.SELECTION
        before = settings.read_bytes()

        ident, name_hash, _ = rows[0]
        rows[0] = (ident, name_hash, json.dumps(dict(monsters[0], Name="other")).encode())
        self.write_tables(
            {
                "stages": [floor, other],
                "monsters": monsters,
                "monsters-bin": pack_rows(rows),
                "__checksum__": "stock",
            }
        )
        with self.assertRaisesRegex(ValueError, "Floor 40 boss unavailable"):
            tower_levels.apply(refs, dict(stage=floor["Id"], boss=104966, revision=1))
        self.assertEqual(settings.read_bytes(), before)

    def test_floor_40_boss_and_levels_restore_independently(self):
        floor, other, monsters, rows = prepare_boss_tower(self.root)
        refs = self.store.references

        def read():
            return source_tables(self.session.handle(request("/static-data/get", {})).body)

        stock = read()
        config = tower_levels.state(refs)["customBoss"]
        self.assertEqual([o["id"] for o in config["choices"]], [104966, 104505])
        edit = dict(stage=floor["Id"], boss=104966, revision=0)
        for invalid in [
            dict(stage="all"),
            dict(stage=other["Id"]),
            dict(boss=0.0),
            dict(boss=True),
            dict(boss=None),
            dict(boss=104503),
            dict(level=60),
        ]:
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                tower_levels.apply(refs, {**edit, **invalid})
        tower_levels.apply(refs, edit)
        with self.assertRaises(tower_levels.LevelChanged):
            tower_levels.apply(refs, edit)
        one = read()
        self.assertEqual(one["stages"][1], stock["stages"][1])
        self.assertNotEqual(one["__checksum__"][1], stock["__checksum__"][1])
        for table in ("monsters", "monsters-bin"):
            self.assertNotEqual(one[table][1], stock[table][1])
        tower_levels.apply(refs, dict(edit, boss=104505, revision=1))
        tower_levels.apply(refs, dict(stage=floor["Id"], level=180, revision=2))
        two = read()
        expected = dict(monsters[2], Id=100142, Name="bad_fairy")
        self.assertEqual(json.loads(two["monsters"][1]), [expected, *monsters[1:]])
        result = binary_rows(two["monsters-bin"][1])
        self.assertEqual(result[0][:2], rows[0][:2])
        self.assertEqual(json.loads(result[0][2]), expected)
        self.assertEqual(result[1:], rows[1:])
        self.assertEqual(json.loads(two["stages"][1])[0]["StandardLevel"]["KakaoGlobal"], 179)
        self.assertEqual(json.loads(two["stages"][1])[1], other)
        tower_levels.apply(refs, dict(stage="all", restore=True, revision=3))
        self.assertEqual(tower_levels.state(refs)["customBoss"]["active"], 104505)
        tower_levels.apply(refs, dict(stage=floor["Id"], level=60, revision=4))
        tower_levels.apply(refs, dict(edit, boss=0, revision=5))
        restored = read()
        self.assertEqual(tower_levels.state(refs)["customBoss"]["active"], 0)
        self.assertEqual(json.loads(restored["stages"][1])[0]["StandardLevel"]["KakaoGlobal"], 59)
        for table in ("monsters", "monsters-bin"):
            self.assertEqual(restored[table][1], stock[table][1])
            self.assertGreater(restored[table][2], two[table][2])

    def test_tower_floor_50_trial_and_restore_renew_only_the_selected_stage(self):
        target = dict(
            Id=tower_trial.STAGE_ID, StageNo=50, Event=["Tower"], StandardLevel={"Default": 59}
        )
        other = dict(target, Id=202020050, StandardLevel={"KakaoGlobal": 72})
        self.write_tables({"stages": [target, other], "__checksum__": "stock"})
        refs = self.store.references
        original = refs.read_bytes("static_data_get.bin")
        last_checksum = "stock"
        last_revision = 1
        for enabled in (True, False):
            with self.subTest(enabled=enabled):
                config = tower_trial.configure(refs, enabled)
                self.assertEqual(config, tower_trial.configure(refs, enabled))
                packet = self.session.handle(request("/static-data/get", {}))
                tables = source_tables(packet.body)
                expected = (
                    dict(target, StandardLevel={"Default": 59, "KakaoGlobal": 129})
                    if enabled
                    else target
                )
                self.assertEqual(json.loads(tables["stages"][1]), [expected, other])
                self.assertGreater(tables["stages"][2], last_revision)
                last_revision = tables["stages"][2]
                check = self.call("/static-data/check-update", {"Checksum": last_checksum})
                self.assertFalse(check["UpToDate"])
                last_checksum = tables["__checksum__"][1]
                self.assertEqual(check["Checksum"], last_checksum)
                self.assertTrue(
                    self.call("/static-data/check-update", {"Checksum": last_checksum})["UpToDate"]
                )
                self.assertEqual(refs.read_bytes("static_data_get.bin"), original)

    def test_tower_editor_preserves_legacy_and_independent_floor_settings(self):
        first = dict(Id=202010001, StageNo=1, Event=["Tower"], StandardLevel={"Default": 4})
        last = dict(
            first, Id=tower_trial.STAGE_ID, StageNo=50, Tilemap={"Default": "tower_boss_05"}
        )
        other = dict(last, Id=202020050)
        self.write_tables({"stages": [first, last, other], "__checksum__": "stock"})
        refs = self.store.references
        path = refs.directory / tower_levels.SELECTION
        path.write_text('{"revision":7,"enabled":true}', encoding="utf-8")
        state = tower_levels.state(refs)
        self.assertEqual([(r["floor"], r["level"]) for r in state["floors"]], [(1, 5), (50, 130)])
        self.assertEqual(state["floors"][-1]["kind"], "boss")
        edit = dict(stage=first["Id"], level=180, revision=7)
        for invalid in [
            dict(level=0),
            dict(level=181),
            dict(level=1.5),
            dict(level=True),
            dict(stage=other["Id"]),
        ]:
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                tower_levels.apply(refs, {**edit, **invalid})
        tower_levels.apply(refs, edit)
        with self.assertRaises(tower_levels.LevelChanged):
            tower_levels.apply(refs, edit)
        stages = json.loads(
            source_tables(self.session.handle(request("/static-data/get", {})).body)["stages"][1]
        )
        self.assertEqual(
            [r["StandardLevel"] for r in stages],
            [
                {"Default": 4, "KakaoGlobal": 179},
                {"Default": 4, "KakaoGlobal": 129},
                {"Default": 4},
            ],
        )
        tower_trial.configure(refs, False)
        tower_levels.apply(refs, dict(edit, level=1, revision=9))
        state = tower_levels.state(refs)
        self.assertEqual([r["level"] for r in state["floors"]], [1, 5])
        tower_levels.apply(refs, dict(stage=first["Id"], restore=True, revision=state["revision"]))
        self.assertFalse(any(row["custom"] for row in tower_levels.state(refs)["floors"]))

    def test_normal_tower_rewards_and_bulk_level_are_catalog_scoped(self):
        floor = dict(
            Id=202010001,
            StageNo=1,
            Event=["Tower"],
            StandardLevel={"Default": 9},
            Rewards={
                "Default": [],
                "KakaoGlobal": [{"ItemId": 70003, "Amount": 40}, {"ItemId": 70004, "Amount": 500}],
            },
        )
        second = dict(floor, Id=202010002, StageNo=2, StandardLevel={"Default": 179})
        other = dict(floor, Id=202020001)
        items = [
            dict(Id=70003, Name="free_gem", SpriteName={"default": "gem"}),
            dict(Id=70004, Name="experience", SpriteName={"default": "exp"}),
        ]
        self.write_tables(
            {"stages": [floor, second, other], "items": items, "__checksum__": "stock"}
        )
        refs = self.store.references
        rewards = tower_levels.state(refs)["floors"][0]["rewards"]
        self.assertEqual([(r["sprite"], r["amount"]) for r in rewards], [("gem", 40), ("exp", 500)])
        bulk = dict(stage="all", level=180, revision=0)
        with self.assertRaises(ValueError):
            tower_levels.apply(refs, dict(bulk, level=181))
        tower_levels.apply(refs, bulk)
        with self.assertRaises(tower_levels.LevelChanged):
            tower_levels.apply(refs, bulk)
        tower_levels.apply(refs, dict(bulk, revision=1))
        state = tower_levels.state(refs)
        self.assertEqual(state["revision"], 1)
        self.assertEqual(
            [(r["level"], r["custom"]) for r in state["floors"]], [(180, True), (180, False)]
        )
        packet = self.session.handle(request("/static-data/get", {}))
        stages = json.loads(source_tables(packet.body)["stages"][1])
        self.assertEqual(stages[0]["StandardLevel"]["KakaoGlobal"], 179)
        self.assertEqual(stages[1:], [second, other])
        tower_levels.apply(refs, dict(bulk, level=150, revision=1))
        restore = dict(stage="all", restore=True, revision=2)
        with self.assertRaises(tower_levels.LevelChanged):
            tower_levels.apply(refs, dict(restore, revision=1))
        tower_levels.apply(refs, restore)
        tower_levels.apply(refs, dict(restore, revision=3))
        state = tower_levels.state(refs)
        self.assertEqual(state["revision"], 3)
        self.assertEqual(
            [(r["level"], r["custom"]) for r in state["floors"]], [(10, False), (180, False)]
        )
        packet = self.session.handle(request("/static-data/get", {}))
        self.assertEqual(
            json.loads(source_tables(packet.body)["stages"][1]), [floor, second, other]
        )

    def test_heavenhold_single_and_bulk_edits_preserve_normal_tower(self):
        normal = dict(Id=202010001, StageNo=1, Event=["Tower"], StandardLevel={"Default": 9})
        first = dict(normal, Id=202020001, StandardLevel={"Default": 59})
        last = dict(
            normal, Id=202020090, StageNo=90, StandardLevel={"Default": 72, "KakaoGlobal": 89}
        )
        stages = [normal, first, last]
        self.write_tables({"stages": stages, "__checksum__": "stock"})
        refs = self.store.references
        tower = tower_levels.HEAVENHOLD_TOWER
        tower_levels.set_level(refs, "all", 130)
        self.assertEqual(
            [r["floor"] for r in tower_levels.state(refs, tower=tower)["floors"]], [1, 90]
        )
        with self.assertRaises(ValueError):
            tower_levels.set_level(refs, normal["Id"], 180, tower=tower)
        tower_levels.apply(refs, dict(stage="all", level=180, revision=1), tower=tower)
        tower_levels.apply(refs, dict(stage=first["Id"], restore=True, revision=2), tower=tower)

        def served_levels():
            packet = self.session.handle(request("/static-data/get", {}))
            return [r["StandardLevel"] for r in json.loads(source_tables(packet.body)["stages"][1])]

        self.assertEqual(
            served_levels(),
            [
                {"Default": 9, "KakaoGlobal": 129},
                first["StandardLevel"],
                {"Default": 72, "KakaoGlobal": 179},
            ],
        )
        tower_levels.apply(refs, dict(stage=first["Id"], level=150, revision=3), tower=tower)
        tower_levels.apply(refs, dict(stage="all", restore=True, revision=4), tower=tower)
        self.assertEqual(
            served_levels(),
            [{"Default": 9, "KakaoGlobal": 129}, first["StandardLevel"], last["StandardLevel"]],
        )
        self.assertEqual(
            [row["level"] for row in tower_levels.state(refs, tower=tower)["floors"]], [60, 90]
        )

    def test_horizon_levels_follow_element_floor_caps_and_restore_independently(self):
        def floor(tower, number, tile):
            return dict(
                Id=tower * 10000 + number,
                StageNo=number,
                Event=["Tower"],
                StandardLevel={"Default": 40 + number},
                Tilemap={"Default": tile},
            )

        fire, water = tower_levels.HORIZON_TOWERS["fire"], tower_levels.HORIZON_TOWERS["water"]
        stages = [
            floor(fire, 1, "tower_fire_battle_2_a"),
            floor(fire, 2, "tower_fire_elite_1"),
            floor(fire, 3, "tower_fire_boss_1"),
            floor(water, 1, "tower_ice_battle_1"),
            floor(tower_levels.HEAVENHOLD_TOWER, 1, "tower_run_9"),
        ]
        self.write_tables(
            {
                "stages": stages,
                "__checksum__": "stock",
                "tower2": {
                    "ElementalTowers": [
                        {"ChapterId": 3, "TotalFloors": {"Default": 3, "KakaoGlobal": 2}},
                        {"ChapterId": 4, "TotalFloors": 1},
                    ]
                },
            }
        )
        refs = self.store.references
        self.assertEqual(
            [r["kind"] for r in tower_levels.state(refs, tower=fire)["floors"]], ["battle", "elite"]
        )
        for stage in (stages[2], stages[3]):
            with self.assertRaises(ValueError):
                tower_levels.set_level(refs, stage["Id"], 180, tower=fire)
        tower_levels.set_level(refs, stages[3]["Id"], 120, tower=water)
        tower_levels.apply(refs, dict(stage="all", level=180, revision=1), tower=fire)
        tower_levels.apply(refs, dict(stage=stages[0]["Id"], restore=True, revision=2), tower=fire)

        def served():
            packet = self.session.handle(request("/static-data/get", {}))
            return [r["StandardLevel"] for r in json.loads(source_tables(packet.body)["stages"][1])]

        original = [row["StandardLevel"] for row in stages]
        expected = list(original)
        expected[1] = dict(expected[1], KakaoGlobal=179)
        expected[3] = dict(expected[3], KakaoGlobal=119)
        self.assertEqual(served(), expected)
        tower_levels.apply(refs, dict(stage="all", restore=True, revision=3), tower=fire)
        expected[1] = original[1]
        self.assertEqual(served(), expected)

    def test_hero_tower_level_scope_and_served_originals(self):
        def stage(tower, number, kind="battle"):
            return dict(
                Id=tower * 10000 + number,
                StageNo=number,
                Event=["Tower"],
                StandardLevel={"Default": 99 + number},
                Tilemap={"Default": f"tower_hero_summerandroid_{kind}"},
                Rewards={"Default": [{"ItemId": 70032, "Amount": 100}]},
            )

        aa72, eunha = 29003, 29001
        stages = [
            stage(aa72, 1),
            stage(aa72, 2, "boss"),
            stage(aa72, 3),
            stage(eunha, 1),
            stage(29002, 1),
            stage(29004, 1),
        ]
        entries = [
            {"ChapterId": 3, "TotalFloor": {"Default": 3, "KakaoGlobal": 2}},
            {"ChapterId": 1, "TotalFloor": 1},
            {"ChapterId": 2, "TotalFloor": 1, "VersionFrom": {"KakaoGlobal": "v9.99"}},
            {"ChapterId": 4, "TotalFloor": 1, "IsBlocked": True},
        ]
        self.write_tables(
            {"stages": stages, "tower2": {"HeroTowers": entries}, "__checksum__": "stock"}
        )
        refs = self.store.references
        response = tower_levels.state(refs, tower=aa72)
        self.assertEqual([r["name"] for r in response["heroTowers"]], ["AA72", "Eunha"])
        self.assertEqual([r["kind"] for r in response["floors"]], ["battle", "boss"])
        self.assertEqual(response["floors"][0]["rewards"][0]["amount"], 100)
        for row in stages[2:]:
            with self.assertRaises(ValueError):
                tower_levels.set_level(refs, row["Id"], 180, tower=aa72)
        tower_levels.apply(refs, dict(stage=stages[3]["Id"], level=123, revision=0), tower=eunha)
        tower_levels.apply(refs, dict(stage="all", level=180, revision=1), tower=aa72)

        def served():
            packet = self.session.handle(request("/static-data/get", {}))
            rows = json.loads(source_tables(packet.body)["stages"][1])
            return [r["StandardLevel"] for r in rows]

        expected = [row["StandardLevel"].copy() for row in stages]
        expected[0]["KakaoGlobal"] = expected[1]["KakaoGlobal"] = 179
        expected[3]["KakaoGlobal"] = 122
        self.assertEqual(served(), expected)
        tower_levels.apply(refs, dict(stage=stages[0]["Id"], restore=True, revision=2), tower=aa72)
        expected[0] = stages[0]["StandardLevel"]
        self.assertEqual(served(), expected)
        tower_levels.apply(refs, dict(stage="all", restore=True, revision=3), tower=aa72)
        expected[1] = stages[1]["StandardLevel"]
        self.assertEqual(served(), expected)

    def test_unexplored_calendar_scoring_shop_and_rank_reward(self):
        self.write_tables(
            {
                "seasondate": {
                    "EventPeriod": [
                        {
                            "Id": 22000001,
                            "From": {"KakaoGlobal": "2026-03-17T14:00:00+09:00"},
                            "To": {"KakaoGlobal": "2026-04-14T13:59:59+09:00"},
                            "RewardUntil": {"KakaoGlobal": "2026-04-21T13:59:59+09:00"},
                        }
                    ]
                },
                "stages": [{"Id": 250020001, "Time": 120, "PartyCount": 3}],
                "items": [{"Id": 70001, "Type": "goods"}, {"Id": 70003, "Type": "goods"}],
                "unexploredexpeditionevents": {
                    "Seasons": [
                        {
                            "Id": 1,
                            "SeasonId": 22000001,
                            "StageId": 250020001,
                            "EventCoinExchangeMagnification": 16800,
                            "EventCoinPlayLimit": 320,
                        }
                    ],
                    "Constants": {
                        "RemainingTimeBonus": 5,
                        "RemainingPartyBonus": 0.1,
                        "PartySwitchingBonus": 0.0235,
                    },
                    "Ranks": [
                        {
                            "EventId": 1,
                            "RankRange": [1, 1],
                            "SeasonRewards": [{"ItemId": 70003, "Amount": 1000}],
                        }
                    ],
                    "Shop": [
                        {
                            "ShopId": 4,
                            "EventId": 1,
                            "Cash": 10,
                            "PurchaseLimitCount": 2,
                            "Rewards": [{"ItemId": 70001, "Amount": 100}],
                        }
                    ],
                },
            }
        )
        self.login()
        call = self.call
        result = {
            "PlayTime": "00:02:00",
            "KillScore": 1680000,
            "Survivors": 3,
            "PartySwitchingCount": 1,
        }
        now = self.enterContext(patch.object(unexplored, "utc_now"))
        now.return_value = datetime(2026, 4, 1, tzinfo=timezone.utc)
        with self.assertRaises(PacketError):
            call(unexplored.END, result)
        self.assertEqual(call(unexplored.TOP)["Rankings"], [])
        self.assertEqual(
            call(unexplored.ENTER, {"IsPartial": False})[unexplored.RESOURCE]["SeasonId"], 1
        )
        with self.assertRaises(PacketError):
            call(unexplored.BUY, {"ShopId": 4, "count": 1})
        done = call(unexplored.END, result, seq=70)
        self.assertEqual(done["TotalScore"], 2223480)
        self.assertTrue(done["NewRecord"])
        self.assertEqual(done[unexplored.RESOURCE]["EventCoinBalance"], 132)
        self.assertEqual(call(unexplored.END, result, seq=70), done)
        self.assertEqual(call(unexplored.MINE)["MyRanking"], 1)
        self.assertEqual(call(unexplored.TOP)["MyEntry"]["Value"], done["TotalScore"])
        self.assertFalse(call(unexplored.END, result)["NewRecord"])
        self.assertEqual(
            call(unexplored.END, result)[unexplored.RESOURCE]["PlayEarnedEventCoin"], 320
        )
        buy = call(unexplored.BUY, {"ShopId": 4, "count": 2}, seq=71)
        self.assertEqual(buy["AddedItems"][0]["Amount"], 200)
        self.assertEqual(call(unexplored.BUY, {"ShopId": 4, "count": 2}, seq=71), buy)
        with self.assertRaises(PacketError):
            call(unexplored.BUY, {"ShopId": 4, "count": 1})
        with self.assertRaises(PacketError):
            call(unexplored.CLAIM)
        now.return_value = datetime(2026, 4, 18, tzinfo=timezone.utc)
        with self.assertRaises(PacketError):
            call(unexplored.END, result)
        claim = call(unexplored.CLAIM, seq=72)
        self.assertEqual(claim["AddedItems"][0]["Amount"], 1000)
        self.assertEqual(call(unexplored.CLAIM, seq=72), claim)
        self.assertTrue(call(unexplored.DOT)["SeasonClaimed"])
        with self.assertRaises(PacketError):
            call(unexplored.CLAIM)
        now.return_value = datetime(2026, 12, 1, tzinfo=timezone.utc)
        self.assertFalse(call(unexplored.DOT)["SeasonId"])
        self.assertEqual(call(unexplored.TOP)["Rankings"], [])
        self.assertEqual(
            call(unexplored.ENTER, {"IsPartial": True})[unexplored.RESOURCE]["SeasonId"], 0
        )
        self.assertNotIn(unexplored.RESOURCE, self.store.account.profile())
        now.return_value = datetime(2026, 4, 18, tzinfo=timezone.utc)
        self.assertEqual(
            call(unexplored.ENTER, {"IsPartial": True})[unexplored.RESOURCE]["EventCoinBalance"],
            300,
        )

    def test_tower_normal_entry_order_progress_rewards_and_replay(self):
        self.login()
        self.assertEqual(self.call("/tower/enter")["UserProgress"]["Towers"], {})
        first = {"StageId": 202010001}
        second = {"StageId": 202010002}
        self.call("/tower/start-stage", first)
        self.call("/tower/open-stage", first)
        clear = dict(first, StageCustom={"StageId": 202010001})
        hit = self.call("/tower/clear-stage/v3", clear, seq=30)
        self.assertEqual(hit["AddedItems"], [{"Id": 0, "ItemId": 70001, "Amount": 10}])
        self.assertEqual(
            hit["UserProgress"]["Towers"]["20201"], {"Floor": 1, "Unlocked": True, "Cleared": True}
        )
        self.assertEqual(self.call("/tower/clear-stage/v3", clear, seq=30), hit)
        self.call("/tower/end-stage", first)
        self.call("/tower/start-stage", first)
        self.assertEqual(self.call("/tower/clear-stage/v3", clear)["AddedItems"], [])
        self.call("/tower/start-stage", second)
        self.call("/tower/end-stage", second)
        with self.assertRaises(PacketError):
            self.call("/tower/clear-stage/v3", dict(second, StageCustom={}))
        self.assertEqual(self.call("/tower/enter")["UserProgress"]["Towers"]["20201"]["Floor"], 2)

    def test_tower_rejects_locked_unpublished_foreign_or_unstarted_stage(self):
        with self.assertRaises(PacketError):
            self.call("/tower/enter")
        self.login()
        for route, body in [
            ("/tower/start-stage", {"StageId": 202010002}),
            ("/tower/start-stage", {"StageId": 290020001}),
            ("/tower/clear-stage/v3", {"StageId": 202010001, "StageCustom": {}}),
            (
                "/tower/clear-stage/v3",
                {"StageId": 202010001, "StageCustom": {"StageId": 202010002}},
            ),
        ]:
            with self.subTest(route=route, body=body), self.assertRaises(PacketError):
                self.call(route, body)
        self.assertEqual(self.store.account.profile()["UserProgress"]["Towers"], {})

    def rift_battle(self, ident, elapsed=50, boost=False, auto=True):
        body = {"StageId": ident}
        self.assertEqual(
            self.call("/rift/open-stage/v3", dict(body, Count=1, IsBoost=boost))["Tilemap"],
            "new_rift_1",
        )
        self.assertTrue(self.call("/rift/start-stage", body)["SendDamage"])
        self.call("/rift/add-loss-time", dict(body, LossTime=1))
        beat = self.call(
            "/rift/beat-monsters/v3", dict(body, MonsterHandleNames=["boss"], PlayTime=elapsed)
        )
        self.assertEqual(beat["PlayedTime"], elapsed)
        return self.call("/rift/clear-stage/v2", dict(body, IsAuto=auto, Damages=[100, 25]))

    def test_rift_rank_unlock_boost_and_atomic_sweep_retry(self):
        self.login()
        stage = {"StageId": 404011009}
        sweep = dict(stage, Count=2, IsBoost=True)
        with self.assertRaises(PacketError):
            self.call("/rift/sweep-stage/v2", sweep)
        with self.assertRaises(PacketError):
            self.call("/rift/start-stage", {"StageId": 404011019})
        slow = self.rift_battle(stage["StageId"], elapsed=140)
        self.assertEqual(slow["DropGold"], 12)
        self.assertEqual(slow["UserProgress"]["StageStates"]["404011019"], 1)
        with self.assertRaises(PacketError):
            self.call("/rift/sweep-stage/v2", sweep)
        won = self.rift_battle(stage["StageId"], boost=True, auto=False)
        self.assertEqual(won["DropGold"], 75)
        self.assertIn({"Id": 0, "ItemId": 70003, "Amount": 50}, won["AddedItems"])
        self.assertEqual(won["UserRecord"]["RiftClearCount"]["401"], 2)
        self.assertFalse(won["UserProgress"]["StageStates"]["404011009"] & 256)
        first = self.call("/rift/sweep-stage/v2", sweep, seq=50)
        self.assertEqual((first["DropGold"], first["AddedItems"]), (150, []))
        self.assertEqual(self.call("/rift/sweep-stage/v2", sweep, seq=50), first)
        self.assertEqual(first["User"]["StageBoostTicket"]["PlayCount"], 3)
        with self.assertRaises(PacketError):
            self.call("/rift/sweep-stage/v2", dict(sweep, Count=1000))
        self.assertEqual(self.store.account.profile()["UserRecord"]["RiftClearCount"]["401"], 4)
        replay = self.rift_battle(stage["StageId"])
        self.assertNotIn(70003, [i["ItemId"] for i in replay["AddedItems"]])
        self.call("/rift/end-stage", stage)
        with self.assertRaises(PacketError):
            self.call("/rift/clear-stage/v2", dict(stage, IsAuto=True, Damages=[]))

    def test_rift_gnome_tickets_stone_selection_and_event_refill(self):
        self.login()
        buy = self.call("/rift/buy-gnome-gold-dungeon-ticket", {"Count": 2}, seq=61)
        self.assertEqual(buy["AddedItems"][0]["Amount"], 2)
        self.assertEqual(
            self.call("/rift/buy-gnome-gold-dungeon-ticket", {"Count": 2}, seq=61), buy
        )
        self.rift_battle(404201085)
        ticket = next(
            i
            for i in self.store.account.profile()["User"]["ItemStackables"]
            if i["ItemId"] == 110008
        )
        self.assertEqual(ticket["Amount"], 1)
        choice = {"UniqueStoneId": 80335, "StoryStoneIds": [80001]}
        selected = self.call(
            "/rift/set-evolvestone-reward", {"RiftRewardType": 4, "RiftEvolveStoneReward": choice}
        )
        self.assertEqual(selected["UserProgress"]["RiftEvolveStoneRewards"]["EvolveNone"], choice)
        with self.assertRaises(PacketError):
            self.call(
                "/rift/set-evolvestone-reward",
                {"RiftRewardType": 5, "RiftEvolveStoneReward": choice},
            )
        won = self.rift_battle(404110020)
        self.assertIn(80335, [i["ItemId"] for i in won["AddedItems"]])
        self.rift_battle(620010019)
        recharged = self.call("/rift/reset-playcount", {"EventId": 1}, seq=89)
        self.assertEqual(recharged["UserEvent"]["LiveEvents"]["1"]["RiftTicket"]["PlayCount"], 0)
        self.assertEqual(self.call("/rift/reset-playcount", {"EventId": 1}, seq=89), recharged)
        self.rift_battle(620010019)
        with self.assertRaises(PacketError):
            self.call("/rift/reset-playcount", {"EventId": 1})
