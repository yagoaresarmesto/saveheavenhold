# SPDX-License-Identifier: Apache-2.0
"""Attendance claims, including the legacy mock and native reward calendars."""

import copy
import json
import sqlite3
import unittest
from datetime import datetime, timedelta, timezone

from guardian_tales.accounts.snapshots import CLIENT
from guardian_tales.content.versions import KR_VERSION, client_identity
from guardian_tales.modes.guild.raid_static import compress, digest
from guardian_tales.rewards.attendance import GUILD_ROUTE, ROUTE
from guardian_tales.runtime.bootstrap import BootstrapSession
from guardian_tales.settlement.village import INT_MAX, MAX_REVISION, current_village
from tests.village.test_village_harvest import NOW, VillageFixture

DAY = 86400
TODAY = datetime.fromtimestamp(NOW, timezone.utc)


class AttendanceRewardTests(VillageFixture, unittest.TestCase):
    def setUp(self):
        super().setUp()
        tables = {
            "attendance": {
                kind: [
                    {
                        "GroupId": group,
                        "Day": day,
                        "Rewards": [{"ItemId": last_item if day == length else 70001, "Amount": 2}],
                    }
                    for day in range(1, length + 1)
                ]
                for kind, group, length, last_item in (
                    ("Monthly", 3, 28, 60001),
                    ("Guild", 2, 7, 270002),
                )
            },
            "items": [
                {"Id": 70001, "Type": "goods"},
                {"Id": 60001, "Type": "material"},
                {"Id": 270002, "Type": "merchenhance"},
            ],
        }
        records = []
        for name, table in tables.items():
            data = json.dumps(table)
            records.extend((name, data, "1", digest(data.encode())))
        (self.references / "static_data_get.bin").write_bytes(
            compress(("\n".join(records) + "\n").encode())
        )
        (self.references / "attendance_mock_catalog.json").write_text("unused legacy catalog")
        previous = (TODAY - timedelta(days=1)).isoformat()
        profile = self.store.account.profile()
        profile["User"].update(MonthlyLoginCount=327, LastAttendanceDate=previous)
        profile["GuildMember"] = {
            "GuildId": 7,
            "UserId": profile["User"]["Id"],
            "AttendanceCount": 206,
            "LastAttendanceAt": previous,
            "Cas": 3,
        }
        self.save_profile(profile)

    def test_native_rewards_cycle_and_claims_stay_independent(self):
        old = self.store.account.profile()
        monthly = self.call(route=ROUTE, sequence=12)
        guild = self.call(route=GUILD_ROUTE, sequence=13)
        self.assertEqual(monthly["User"]["MonthlyLoginCount"], 328)
        self.assertEqual(
            monthly["UserRecord"]["LoginDayCount"], old["UserRecord"]["LoginDayCount"] + 1
        )
        self.assertEqual(guild["GuildMember"]["AttendanceCount"], 200)
        saved = self.store.account.profile()
        self.assertEqual(saved["GuildMember"]["AttendanceCount"], 207)
        for response, item_id in ((monthly, 60001), (guild, 270002)):
            (reward,) = response["AddedItems"]
            self.assertEqual((reward["ItemId"], reward["Amount"]), (item_id, 2))
            self.assertIn(reward["Id"], {row["Id"] for row in saved["User"]["ItemStackables"]})
        fetched = self.call(route="/auth/fetch-account", sequence=15, now=NOW + DAY)
        self.assertEqual(fetched["User"]["MonthlyLoginCount"], 300)
        member = self.call(route="/guild/get-my-guild", sequence=16)["GuildMember"]
        self.assertEqual(member["AttendanceCount"], 200)
        self.assertEqual(member["LastAttendanceAt"], guild["GuildMember"]["LastAttendanceAt"])
        self.assertEqual(self.store.account.profile(), saved)
        for route, seq, first in ((ROUTE, 12, monthly), (GUILD_ROUTE, 13, guild)):
            self.assertEqual(
                self.call(route=route, sequence=seq)["AddedItems"], first["AddedItems"]
            )
            self.assertEqual(self.call(route=route, sequence=seq + 10)["AddedItems"], [])
        self.assertEqual(self.store.account.profile(), saved)

        self.db.close()
        self.db = sqlite3.connect(self.state / "server.sqlite3")
        self.open_session(True)
        for route, seq in ((ROUTE, 12), (GUILD_ROUTE, 13)):
            self.assertEqual(self.call(route=route, sequence=seq, now=NOW + DAY)["AddedItems"], [])
        self.assertEqual(self.store.account.profile(), saved)
        monthly = self.call(route=ROUTE, sequence=30, now=NOW + DAY)
        guild = self.call(route=GUILD_ROUTE, sequence=31, now=NOW + DAY)
        self.assertEqual(monthly["User"]["MonthlyLoginCount"], 301)
        self.assertEqual(guild["GuildMember"]["AttendanceCount"], 201)
        for response in (monthly, guild):
            self.assertEqual(response["AddedItems"], [{"Id": 0, "ItemId": 70001, "Amount": 2}])

    def test_kr_midnight_resets_both_calendars_once_across_logins(self):
        self.store.references.client = client_identity(KR_VERSION)
        reset = TODAY.replace(hour=15, minute=0, second=0, microsecond=0).timestamp()
        for i, route in enumerate((ROUTE, GUILD_ROUTE)):
            self.assertTrue(self.call(route=route, sequence=10 + i, now=reset - 1)["AddedItems"])
        before = self.call(route="/auth/fetch-account", sequence=12, now=reset - 1)
        self.assertEqual(before["User"]["MonthlyLoginCount"], 328)
        after = self.call(route="/auth/fetch-account", sequence=13, now=reset)
        self.assertEqual(after["User"]["MonthlyLoginCount"], 300)
        for i, route in enumerate((ROUTE, GUILD_ROUTE)):
            self.assertTrue(self.call(route=route, sequence=14 + i, now=reset)["AddedItems"])
        saved = self.store.account.profile()
        self.assertEqual(saved["User"]["MonthlyLoginCount"], 301)
        self.assertEqual(saved["GuildMember"]["AttendanceCount"], 201)
        tomorrow = (TODAY + timedelta(days=1)).date().isoformat()
        self.assertTrue(saved["User"]["LastAttendanceDate"].startswith(tomorrow + "T00:00:00"))
        # Reopen the saved account with the installed KR manifest, including sign-in.
        (self.references.parent / "content-manifest.json").write_text(
            json.dumps({"client": client_identity(KR_VERSION)})
        )
        self.db.close()
        self.db = sqlite3.connect(self.state / "server.sqlite3")
        self.open_session()
        self.assertEqual(self.store.references.client, client_identity(KR_VERSION))
        for i, route in enumerate((ROUTE, GUILD_ROUTE)):
            for j, offset in enumerate((60, 9 * 3600, DAY - 1)):
                retry = self.call(route=route, sequence=20 + 3 * i + j, now=reset + offset)
                self.assertEqual(retry["AddedItems"], [])
        self.assertEqual(self.store.account.profile()["User"], saved["User"])

    def test_global_restart_at_korean_midnight_does_not_repeat_either_reward(self):
        kst_reset = TODAY.replace(hour=15, minute=0, second=0, microsecond=0)
        utc_reset = (kst_reset + timedelta(hours=9)).timestamp()
        routes = (ROUTE, GUILD_ROUTE)
        for i, route in enumerate(routes):
            claim = self.call(route=route, sequence=10 + i, now=kst_reset.timestamp() - 1)
            self.assertTrue(claim["AddedItems"])
        saved = self.store.account.profile()
        self.db.close()
        self.db = sqlite3.connect(self.state / "server.sqlite3")
        self.open_session()
        for i, route in enumerate(routes):
            for j, now in enumerate((kst_reset.timestamp(), utc_reset - 1)):
                retry = self.call(route=route, sequence=20 + 2 * i + j, now=now)
                self.assertEqual(retry["AddedItems"], [])
        self.assertEqual(self.store.account.profile()["User"], saved["User"])
        self.assertEqual(self.store.account.profile()["GuildMember"], saved["GuildMember"])
        for i, route in enumerate(routes):
            self.assertTrue(self.call(route=route, sequence=30 + i, now=utc_reset)["AddedItems"])
            self.assertEqual(
                self.call(route=route, sequence=40 + i, now=utc_reset)["AddedItems"], []
            )

    def test_kr_existing_utc_claim_after_korean_midnight_stays_claimed(self):
        self.store.references.client = client_identity(KR_VERSION)
        profile = self.store.account.profile()
        stamp = TODAY.replace(hour=16, minute=30)
        profile["User"]["LastAttendanceDate"] = stamp.isoformat()
        self.save_profile(profile)
        retry = self.call(route=ROUTE, now=stamp.timestamp() + 9 * 3600)
        self.assertEqual(retry["AddedItems"], [])
        self.assertEqual(retry["User"]["MonthlyLoginCount"], 327)

    def test_failed_inventory_delivery_keeps_both_calendar_and_reward_unclaimed(self):
        self.db.execute(
            "CREATE TRIGGER reject_reward BEFORE INSERT ON attendance_reward_requests "
            "BEGIN SELECT RAISE(ABORT,'synthetic failure'); END"
        )
        self.db.commit()
        before = list(self.db.iterdump())
        for route, seq in ((ROUTE, 12), (GUILD_ROUTE, 13)):
            with self.assertRaises(sqlite3.IntegrityError):
                self.call(route=route, sequence=seq)
        self.assertEqual(list(self.db.iterdump()), before)

    def test_existing_mock_claim_keeps_its_day_and_request_receipt(self):
        day = TODAY.date().isoformat()
        with self.db:
            self.db.execute("INSERT INTO attendance_claims VALUES(?,327)", (day,))
            self.db.execute(
                "INSERT INTO attendance_mock_requests VALUES(?,?)",
                (self.session.request_epoch + ":12", day),
            )
        before = self.store.account.profile()
        self.assertEqual(self.call(route=ROUTE, sequence=13)["AddedItems"], [])
        self.assertEqual(self.call(route=ROUTE, sequence=12, now=NOW + DAY)["AddedItems"], [])
        self.assertEqual(self.store.account.profile(), before)
        claim = self.call(route=ROUTE, sequence=14, now=NOW + DAY)
        self.assertEqual(claim["User"]["MonthlyLoginCount"], 328)
        self.assertEqual(claim["AddedItems"][0]["ItemId"], 60001)


class AttendanceMockTests(VillageFixture, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.mock_catalog = {"client": CLIENT, "origin_group": 1, "active_group": 3, "days": 28}
        self.mock_path = self.references / "attendance_mock_catalog.json"
        self.write_mock_catalog()
        profile = self.store.account.profile()
        profile["User"].update(
            MonthlyLoginCount=318, LastAttendanceDate=(TODAY - timedelta(days=1)).isoformat()
        )
        self.save_profile(profile)

    def write_mock_catalog(self):
        self.mock_path.write_text(json.dumps(self.mock_catalog))

    def call(self, body=None, route=ROUTE, sequence=91, now=NOW):
        return super().call(body, route, sequence, now)

    def test_mock_advances_only_date_calendar_login_count_and_both_revisions(self):
        profile = self.store.account.profile()
        expected = copy.deepcopy(profile)
        expected["User"].update(
            MonthlyLoginCount=319, LastAttendanceDate=TODAY.isoformat(timespec="microseconds")
        )
        expected["User"]["Cas"] += 1
        expected["UserRecord"]["LoginDayCount"] += 1
        expected["UserRecord"]["Cas"] += 1
        seed = self.db.execute("SELECT startup_reads FROM imported_account").fetchone()[0]
        source = self.source.read_bytes()
        village = current_village(self.db)
        self.assertEqual(
            self.call(),
            {"User": expected["User"], "UserRecord": expected["UserRecord"], "AddedItems": []},
        )
        self.assertEqual(self.store.account.profile(), expected)
        self.assertEqual(current_village(self.db), village)
        self.assertEqual(self.source.read_bytes(), source)
        self.assertEqual(
            self.db.execute("SELECT startup_reads FROM imported_account").fetchone()[0], seed
        )
        self.assertEqual(
            self.db.execute("SELECT day,attendance_count FROM attendance_claims").fetchone(),
            (TODAY.date().isoformat(), 319),
        )

    def test_mock_never_reads_missing_or_malformed_reward_catalogs(self):
        rewards = self.references / "attendance_catalog.json"
        self.assertFalse(rewards.exists())
        self.call()
        rewards.write_text("invalid JSON with unsupported random inventory rewards")
        before = self.store.account.profile()
        self.call(sequence=92, now=NOW + DAY)
        after = self.store.account.profile()
        for key in ("Assets", "ItemWeapons", "ItemStackables", "ItemMiscs", "ItemIdCounter"):
            self.assertEqual(before["User"][key], after["User"][key])

    def test_reconnect_retry_after_a_later_day_returns_current_state_without_advancing_again(self):
        self.call()
        self.call(sequence=92, now=NOW + DAY)
        self.mock_path.unlink()
        profile = self.store.account.profile()
        before = list(self.db.iterdump())
        self.assertEqual(self.call({}, now=NOW + 2 * DAY)["User"], profile["User"])
        self.assertEqual(list(self.db.iterdump()), before)

    def test_new_request_same_day_records_no_second_claim_or_profile_change(self):
        self.call()
        profile = self.store.account.profile()
        self.mock_path.unlink()
        self.call(sequence=92, now=NOW + 100)
        self.assertEqual(self.store.account.profile(), profile)
        self.assertEqual(self.db.execute("SELECT count(*) FROM attendance_claims").fetchone()[0], 1)
        self.assertEqual(
            self.db.execute("SELECT count(*) FROM attendance_mock_requests").fetchone()[0], 2
        )

    def test_official_same_day_capture_is_not_reclaimed_and_its_retry_stays_noop_tomorrow(self):
        profile = self.store.account.profile()
        profile["User"]["LastAttendanceDate"] = TODAY.isoformat()
        self.save_profile(profile)
        self.mock_path.unlink()
        self.call()
        self.call(now=NOW + DAY)
        self.assertEqual(self.store.account.profile(), profile)
        self.assertEqual(self.db.execute("SELECT count(*) FROM attendance_claims").fetchone()[0], 0)

    def test_existing_daily_receipt_prevents_reclaim_even_if_saved_date_is_older(self):
        self.db.execute(
            "INSERT INTO attendance_claims VALUES(?,?)", (TODAY.date().isoformat(), 319)
        )
        self.db.commit()
        profile = self.store.account.profile()
        self.call()
        self.assertEqual(self.store.account.profile(), profile)

    def test_reopen_reconnect_and_new_login_keep_the_saved_daily_fence(self):
        first = self.call()
        self.db.close()
        self.db = sqlite3.connect(self.state / "server.sqlite3")
        self.open_session(True)
        before = list(self.db.iterdump())
        self.assertEqual(self.call(), first)
        self.assertEqual(list(self.db.iterdump()), before)
        self.open_session(False)
        self.call()
        self.assertEqual(self.store.account.profile()["User"], first["User"])
        self.call(sequence=92, now=NOW + DAY)
        self.assertEqual(self.store.account.profile()["User"]["MonthlyLoginCount"], 320)

    def test_calendar_group_legacy_count_first_day_and_28_day_rollover(self):
        original = self.store.account.profile()
        for index, (count, expected) in enumerate(
            ((0, 301), (18, 119), (218, 219), (328, 301), (28, 301), (300, 301))
        ):
            profile = copy.deepcopy(original)
            profile["User"]["MonthlyLoginCount"] = count
            self.save_profile(profile)
            self.call(sequence=91 + index, now=NOW + index * DAY)
            self.assertEqual(self.store.account.profile()["User"]["MonthlyLoginCount"], expected)

    def test_date_comparison_uses_utc_for_offset_and_dotnet_fractional_timestamps(self):
        profile = self.store.account.profile()
        offset = TODAY.astimezone(timezone(timedelta(hours=14)))
        profile["User"]["LastAttendanceDate"] = (
            offset.strftime("%Y-%m-%dT%H:%M:%S") + ".1234567+14:00"
        )
        self.save_profile(profile)
        self.call()
        self.assertEqual(self.store.account.profile(), profile)
        self.call(sequence=92, now=NOW + DAY)
        self.assertEqual(self.store.account.profile()["User"]["MonthlyLoginCount"], 319)

    def test_missing_naive_malformed_and_future_saved_dates_reject_without_writes(self):
        original = self.store.account.profile()
        for value in (
            None,
            True,
            "bad",
            "2026-11-18T00:00:00",
            "2026-13-01T00:00:00Z",
            (TODAY + timedelta(days=1)).isoformat(),
        ):
            profile = copy.deepcopy(original)
            profile["User"]["LastAttendanceDate"] = value
            self.save_profile(profile)
            self.reject_without_writes()

    def test_invalid_counters_owners_and_revision_limits_reject_without_writes(self):
        original = self.store.account.profile()
        for section, field, value in (
            ("User", "MonthlyLoginCount", True),
            ("User", "MonthlyLoginCount", 329),
            ("User", "MonthlyLoginCount", -1),
            ("User", "Cas", MAX_REVISION),
            ("UserRecord", "Cas", MAX_REVISION),
            ("UserRecord", "LoginDayCount", INT_MAX),
            ("UserRecord", "UserId", 1),
        ):
            profile = copy.deepcopy(original)
            profile[section][field] = value
            self.save_profile(profile)
            self.reject_without_writes()

    def test_authentication_parameterless_body_and_operation_identity(self):
        for body in ([], False, {"Reward": True}, {"Day": 19}):
            self.reject_without_writes(body)
        for op in (None, "", "x" * 201):
            with self.assertRaises(ValueError):
                self.store.account.claim_attendance(TODAY, operation_id=op)
        with self.assertRaises(ValueError):
            self.store.account.claim_attendance(datetime(2026, 11, 18), operation_id="naive-clock")
        self.session = BootstrapSession(self.store)
        self.reject_without_writes()

    def test_explicit_matching_mock_configuration_is_required_before_skipping_a_reward(self):
        original = copy.deepcopy(self.mock_catalog)
        for key, value in (
            ("client", {}),
            ("origin_group", True),
            ("active_group", 0),
            ("days", True),
            ("days", 29),
        ):
            self.mock_catalog = dict(original, **{key: value})
            self.write_mock_catalog()
            self.reject_without_writes()
        self.mock_path.write_text(" " * 4097)
        self.reject_without_writes()
        self.mock_path.unlink()
        self.reject_without_writes()

    def test_mock_receipt_failure_rolls_back_profile_and_daily_claim(self):
        self.db.execute(
            "CREATE TRIGGER reject_mock BEFORE INSERT ON attendance_mock_requests BEGIN SELECT RAISE(ABORT,'synthetic failure'); END"
        )
        self.db.commit()
        before = list(self.db.iterdump())
        with self.assertRaises(sqlite3.IntegrityError):
            self.call()
        self.assertEqual(list(self.db.iterdump()), before)
