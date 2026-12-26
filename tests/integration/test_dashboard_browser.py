# SPDX-License-Identifier: Apache-2.0
"""Chromium checks against real loopback servers and disposable saves."""

import json
import os
import tempfile
import unittest
from pathlib import Path

from guardian_tales.content.reference import ReferenceData
from guardian_tales.inventory_panel.routes import TITLES
from guardian_tales.inventory_panel.server import InventoryServer
from guardian_tales.modes.guild import guild_raid
from guardian_tales.runtime.state_lock import StateLock
from guardian_tales.web_panel.routes import MODES
from guardian_tales.web_panel.server import WebPanel
from tests.campaign.test_solo_dungeons import prepare_boss_tower, write_tables
from tests.guild.test_guild_raid import synthetic_catalog, synthetic_static
from tests.guild.test_raid_panel import prepare_raid_variants
from tests.inventory.test_inventory_panel import prepare_inventory, seed_mastery


@unittest.skipUnless(
    os.environ.get("GT_BROWSER_TESTS") == "1", "set GT_BROWSER_TESTS=1 for Chromium"
)
class DashboardBrowserTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from playwright.sync_api import expect, sync_playwright

        cls.expect = staticmethod(expect)
        driver = cls.enterClassContext(sync_playwright())
        cls.browser = driver.chromium.launch()
        cls.addClassCleanup(cls.browser.close)

    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.refs = ReferenceData(self.root)
        self.errors = []

    def open_dashboard(self, panel, path="/"):
        panel.start()
        self.addCleanup(panel.stop)
        page = self.browser.new_page()
        page.set_default_timeout(6000)
        self.addCleanup(page.close)
        page.on("pageerror", lambda error: self.errors.append(str(error)))
        page.on("response", self.check_asset)
        page.goto(f"http://127.0.0.1:{panel.server_port}{path}")
        return page

    def check_asset(self, response):
        if response.request.resource_type in ("script", "stylesheet") and response.status >= 400:
            self.errors.append(f"{response.status} {response.url}")

    def test_dashboard_boots_every_tab_and_equipment_preview(self):
        db = prepare_inventory(self.root)
        panel = InventoryServer(0, db, self.refs, self.root)
        page = self.open_dashboard(panel)
        origin = f"http://127.0.0.1:{panel.server_port}"
        # The synthetic save lacks some mode data. The shell still has to work.
        for path in (
            [mode.path for mode in MODES] + ["/" + slug for slug in TITLES] + ["/equipment/preview"]
        ):
            with self.subTest(path=path):
                response = page.goto(origin + path)
                self.assertEqual(response.status, 200)
                active = "/equipment" if path == "/equipment/preview" else path
                self.expect(page.locator(".dashboard-tabs [aria-current]")).to_have_attribute(
                    "href", active
                )
                self.expect(page.locator(".dashboard-rail")).to_be_visible()
                self.expect(page.locator("#backend-state")).to_be_visible()
                self.assertEqual(self.errors, [])

    def test_compact_layout_search_and_remembered_navigation(self):
        db = prepare_inventory(self.root)
        page = self.open_dashboard(InventoryServer(0, db, self.refs, self.root))
        page.set_viewport_size({"width": 480, "height": 800})
        page.locator(".density-switch").click()
        search = page.locator("#search")
        search.fill("Item 3")
        page.locator(".search-field").filter(has=search).locator(".clear-search").click()
        self.expect(search).to_have_value("")
        page.locator('.dashboard-tabs a[href="/card"]').click()
        self.expect(page.locator(".density-switch")).to_have_attribute("aria-pressed", "true")
        sections = page.locator(".dashboard-sections")
        sections.get_by_text("Game modes").click()
        self.expect(sections.get_by_text("Inventory")).to_have_attribute("href", "/card")
        sections.get_by_text("Inventory").click()
        self.expect(page.locator("#cards .missing")).to_have_count(4)

    def tearDown(self):
        self.assertEqual(self.errors, [])

    def test_select_raid_rotation_and_reload(self):
        catalog = synthetic_catalog()
        (self.root / guild_raid.CATALOG).write_text(json.dumps(catalog))
        (self.root / "static_data_get.bin").write_bytes(synthetic_static(catalog))
        page = self.open_dashboard(WebPanel(self.refs, 0))
        season = page.locator("#season")
        self.expect(season).to_have_value("2")
        season.select_option("1")
        page.locator("#apply").click()
        self.expect(page.locator("#feedback")).to_contain_text("Rotation applied")
        page.reload()
        self.expect(season).to_have_value("1")
        self.assertEqual(guild_raid.load_selection(self.refs)["season_id"], 1)

    def test_custom_raid_keeps_the_stock_jp_attack_until_explicitly_overridden(self):
        prepare_raid_variants(self.root)
        page = self.open_dashboard(WebPanel(self.refs, 0))
        self.expect(page.locator("#season option:checked")).to_have_text("Season 2 · JP 2/4")
        self.expect(page.locator("#active-bosses .jp-badge")).to_have_count(2)
        page.get_by_text("Custom lineup", exact=True).click()
        attacks = page.locator('#slots select[name="attack"]')
        shared, viper = attacks.nth(2), attacks.nth(3)
        self.expect(shared).to_be_disabled()
        self.expect(shared.locator("option:checked")).to_have_text("3,000 · Std = JP")
        self.expect(viper.locator("option:checked")).to_have_text("Auto · 1,500 · JP")
        for value, attack, jp in (("3000", "3,000", False), ("", "1,500", True)):
            viper.select_option(value)
            page.locator("#apply").click()
            self.expect(page.locator("#feedback")).to_contain_text("applied")
            page.reload()
            self.expect(viper).to_be_visible()
            self.expect(viper).to_have_value(value)
            stats = page.locator("#active-bosses .raid-stats").nth(3)
            self.expect(stats).to_contain_text(attack)
            self.expect(stats.locator(".jp-badge")).to_have_count(int(jp))

    def test_apply_and_restore_tower_level(self):
        stage = dict(
            Id=202010001,
            StageNo=1,
            Event=["Tower"],
            StandardLevel={"Default": 15},
            Rewards={"Default": []},
        )
        write_tables(self.root, {"stages": [stage], "__checksum__": "synthetic"})
        page = self.open_dashboard(WebPanel(self.refs, 0), "/towers")
        current = page.locator("#current")
        self.expect(current).to_have_text("16")
        page.locator("#level").fill("45")
        page.locator('.dashboard-tabs a[href="/raid"]').click()
        dialog = page.get_by_role("dialog")
        self.expect(dialog).to_contain_text("Unsaved changes")
        dialog.get_by_role("button", name="Cancel").click()
        self.expect(page.locator("#level")).to_have_value("45")
        page.locator("#apply").click()
        self.expect(current).to_have_text("45")
        page.locator("#restore").click()
        self.expect(current).to_have_text("16")

    def test_boss_and_floor_drafts_are_independent(self):
        prepare_boss_tower(self.root)
        page = self.open_dashboard(WebPanel(self.refs, 0), "/towers#custom")
        page.locator("#boss-search").fill("calypso")
        page.locator("#boss-choices label").click()
        page.locator("#level").fill("45")
        page.locator("#boss-apply").click()
        self.expect(page.locator("#feedback")).to_contain_text("applied to floor 40")
        self.expect(page.locator("#level")).to_have_value("45")
        page.locator("#boss-search").fill("104505")
        page.locator("#boss-choices label").click()
        page.locator("#apply").click()
        self.expect(page.locator("#current")).to_have_text("45")
        self.expect(page.locator("#boss-apply")).to_be_enabled()
        self.expect(page.locator("#boss-options input:checked")).to_have_value("104505")

    def test_mastery_presets_restore_drafts_without_applying(self):
        db = prepare_inventory(self.root)
        seed_mastery(self.root)
        page = self.open_dashboard(InventoryServer(0, db, self.refs, self.root), "/mastery")
        levels = page.locator("#classes input")
        self.expect(levels.first).to_have_value("12")
        page.locator("#reset").click()
        page.locator("#budget").fill("450")
        page.locator("#presets").click()
        page.locator("#setup-name").fill("Test plan")
        page.locator("#save").click()
        self.expect(page.locator("#saved")).to_contain_text("Test plan")
        page.locator("#close").click()
        page.locator("#undo").click()
        self.expect(levels.first).to_have_value("12")
        page.locator("#presets").click()
        page.locator("#saved").get_by_text("Load").click()
        self.expect(page.locator("#budget")).to_have_value("450")
        self.expect(levels.first).to_have_value("0")
        self.expect(page.locator("#apply")).to_be_enabled()
        page.reload()
        self.expect(levels.first).to_have_value("12")

    def test_colosseum_hero_picker_and_exclusive_weapon(self):
        db = prepare_inventory(self.root)
        page = self.open_dashboard(InventoryServer(0, db, self.refs, self.root))
        hero = dict(
            id=1,
            name="Test hero",
            spec=1001,
            level=150,
            stars=6,
            weapons=["sword"],
            shields=[],
            weaponFamily=42,
            element="Fire",
        )
        sword = dict(id=9, name="Signature", spec=99, stars=5, kind="sword", exclusiveFor=42)
        roster = dict(
            heroes=[dict(hero, id=2, stars=5, name="Other"), hero],
            items=[dict(sword, id=8, exclusiveFor=0, name="Ordinary"), sword],
            teams=[],
            presets=[],
            slots=[None] * 3,
        )
        page.route("**/api/colosseum", lambda route: route.fulfill(json=roster))
        page.locator('.dashboard-sections a[href="/raid"]').click()
        page.locator('.dashboard-tabs a[href="/colosseum"]').click()
        page.locator('#grid [data-cell="4"]').click()
        choices = page.locator("#choices button")
        self.expect(choices.first).to_contain_text("Test hero")
        choices.first.click()
        self.expect(page.locator("#grid .filled")).to_have_attribute("data-cell", "4")
        weapon = page.locator('#members [data-field="Weapon1"]')
        self.expect(weapon).to_have_attribute("title", "Weapon · Signature · 5★ · #9")
        weapon.click()
        self.expect(choices.first).to_contain_text("Signature")
        self.expect(choices.first).to_have_attribute("aria-pressed", "true")

    def test_equipment_dialogs_render_their_own_previews(self):
        db = prepare_inventory(self.root)
        page = self.open_dashboard(InventoryServer(0, db, self.refs, self.root))
        page.locator("#open-equipment-catalog").click()
        page.locator("#catalog-items button").first.click()
        self.expect(page.locator("#catalog-name")).to_have_text("Basic Sword Normal")
        page.locator("#catalog-close").click()
        page.locator("#open-custom").click()
        self.expect(page.locator("#base-grid")).to_contain_text("Item 5")
        page.locator("#look-grid button").first.click()
        self.expect(page.locator("#custom-preview")).to_contain_text("Master Sword Normal")
        page.locator("#custom-close").click()
        self.expect(page.locator("#custom-weapon")).to_be_hidden()

    def test_filter_equipment_and_cancel_bulk_card_grant(self):
        db = prepare_inventory(self.root)
        page = self.open_dashboard(InventoryServer(0, db, self.refs, self.root))
        page.locator("#search").fill("Item 3")
        self.expect(page.locator("button.tile")).to_have_count(1)
        page.locator("button.tile").click()
        self.expect(page.locator("#detail-name")).to_have_text("Item 3")
        page.locator('a[href="/card"]').click()
        self.expect(page.locator("#cards .missing")).to_have_count(4)
        page.locator("#all-missing").click()
        dialog = page.get_by_role("dialog")
        dialog.get_by_role("button", name="Cancel").click()
        self.expect(dialog).to_be_hidden()
        page.reload()
        self.expect(page.locator("#cards .missing")).to_have_count(4)

    def test_save_protection_and_reopen_inventory(self):
        db = prepare_inventory(self.root)
        page = self.open_dashboard(InventoryServer(0, db, self.refs, self.root))
        button = page.locator("#copy-protection")
        self.expect(button).to_have_text("Unlock")
        button.click()
        self.expect(button).to_have_text("Lock")
        page.reload()
        self.expect(button).to_have_text("Lock")

    def test_access_recheck_locks_on_error_and_recovers_without_reload(self):
        db = prepare_inventory(self.root)
        page = self.open_dashboard(InventoryServer(0, db, self.refs, self.root))
        button = page.locator("#copy-protection")
        self.expect(button).to_be_enabled()
        page.route("**/api/game/status", lambda route: route.fulfill(status=503, body="offline"))
        page.evaluate("window.dispatchEvent(new Event('focus'))")
        self.expect(button).to_be_disabled()
        self.expect(page.locator("#equipment-access")).to_contain_text("Cannot check")
        page.unroute("**/api/game/status")
        with StateLock(self.root):
            page.evaluate("window.dispatchEvent(new Event('focus'))")
            self.expect(page.locator("#equipment-access")).to_contain_text("close Guardian Tales")
            self.expect(button).to_be_disabled()
        page.evaluate("window.dispatchEvent(new Event('focus'))")
        self.expect(button).to_be_enabled()
        self.expect(page.locator("#equipment-access")).to_be_hidden()

    def test_active_save_is_read_only_until_released(self):
        db = prepare_inventory(self.root)
        with StateLock(self.root):
            page = self.open_dashboard(InventoryServer(0, db, self.refs, self.root))
            button = page.locator("#copy-protection")
            self.expect(page.locator("#equipment-access")).to_be_visible()
            self.expect(button).to_be_disabled()
        page.reload()
        self.expect(button).to_be_enabled()
        self.expect(page.locator("#equipment-access")).to_be_hidden()
