# Regression test groups

The suite uses standard-library `unittest`. Each group has a package under
`tests/`, and [groups.json](groups.json) lists the modules in each package.
The [Tests workflow](../.github/workflows/ci.yml) runs the suite on Linux
with Python 3.11 and 3.13. Separate jobs run Chromium and the Windows
launcher tests on pushes and pull requests. Local validation skips tests
that require a different platform or optional tools.

Run these commands from the repository root, with the project's Python environment:

```sh
python -m guardian_tales validate --list-groups
python -m guardian_tales validate --group inventory
python -m guardian_tales validate --group teams --group guild
python -m guardian_tales validate
```

`--list-groups` discovers and counts tests without executing them. Repeated
`--group` options select a union, so each selected test runs once in discovery
order. Omit `--group` or use `--group all` to run the full suite sequentially.

| Group | Area |
|---|---|
| [core](core/) | Launcher setup and update previews, bootstrap packets, LZ4 and validation-runner checks |
| [account](account/) | Snapshot import, profiles, Colosseum practice defenses, Backroom entry and local administration |
| [content](content/) | Content packs, references, archives, static nickname policy and catalog contracts |
| [campaign](campaign/) | Story progress, Expedition stages, Arena and Death Match practice, and play menus |
| [heroes](heroes/) | Hero experience, evolution, official Myth, individual and auto awakening, limit breaks, free Hero Reset, blessings, equipment, training caps and Training Room slots |
| [inventory](inventory/) | Inventory dashboard, hidden collections, custom weapons, equipment, relics and jewels |
| [teams](teams/) | Single-party and multi-party presets, slot selection, editing, reordering, deletion and response payloads |
| [rewards](rewards/) | Missions, challenges, knowledge, passes, temporal events, stamina and attendance |
| [summons](summons/) | Saved wishlists, hero/weapon draws and imported summon state |
| [village](village/) | Harvest, gifts, obstacles, basecamp and guardian mastery |
| [guild](guild/) | Guild reads, Raid, Meteor, Dungeon Kingdom Arena and Guild War |
| [tetis](tetis/) | Offline battles, archived seasons, tactics progression, sweeps and the web editor |
| [orbital](orbital/) | Orbital Lift entry, progress, formation saves and board editor |
| [android](android/) | Temporary Android bridge configuration and restoration |
| [integration](integration/) | Client certificates, loopback TLS and transport, resource serving, lobby notices and dashboard browser checks |

Grouping is by module responsibility. Some modules contain both small contract
tests and integration checks; the labels do not replace their individual test
descriptions. Counts are calculated from discovery rather than pinned in the
catalog. To run just the jewel upgrade tests, use the module's import path:

```sh
python -m unittest tests.inventory.test_jewel_upgrade
```

Prepare loopback TLS certificates for the complete/integration suite as described
in [development](../docs/development.md#run-tests). Tests use synthetic or temporary
state. Group selection does not access the saved game account or live emulator.
The supported validation entry point checks every group against discovered files
and cases before executing a selection. Unknown groups, unassigned/stale files,
undiscovered modules, duplicate module assignments and duplicate test identities
fail rather than silently narrowing coverage.

Shared fixture data lives in [fixtures/](fixtures/). Tests also import Python
helpers from modules such as [test_snapshots.py](account/test_snapshots.py),
[test_village_harvest.py](village/test_village_harvest.py),
[test_guild_raid.py](guild/test_guild_raid.py),
[test_guardian_mastery.py](village/test_guardian_mastery.py) and
[test_preset_edit.py](teams/test_preset_edit.py). The Orbital panel tests use
`prepare_inventory` from [test_inventory_panel.py](inventory/test_inventory_panel.py).

Place each new `test_*.py` module in its group's directory and register its
dotted name (e.g. `inventory.test_jewel_upgrade`) exactly once in `groups.json`.
Imports of shared fixtures do not require assigning their modules to a second
group. Run the relevant groups during iteration and the complete suite before
publishing a verified change.

## Regional profiles and content

The Windows launcher tests switch between Global and KR, reopen the launcher
and check both installation orders. Update tests use disposable SQLite saves
and check each region's progress, settings and manifest after successful
updates and a failed update followed by a retry. The separate
[macOS build check](../experiments/macos-launcher/smoke.py) verifies both
saves, settings and the active region when updating the packaged application.

Content pack tests allow undeclared optional catalogs. They verify that
missing or changed files listed in the manifest fail verification and that
a failed replacement keeps the existing installation and save intact.

## Dashboard browser checks

The default suite checks that rendered pages and their imports resolve to
registered assets. The [Chromium tests](integration/test_dashboard_browser.py)
open all dashboard tabs and the equipment preview on disposable loopback servers.
They exercise compact navigation, search, pending edits, Raid rotations,
JP attack selection and restoring automatic values, Tower bosses and levels,
the Colosseum picker, Mastery presets, equipment dialogs, card cancellation
and inventory access after a lock or connection failure.

The tests use synthetic catalogs and temporary databases. The Colosseum picker
test supplies a small synthetic roster directly to the browser. These checks
do not connect to a running dashboard or an Android client.

Install the optional browser tools in a development environment with network
access. From PowerShell, run

```powershell
python -m pip install "playwright==1.57.0"
python -m playwright install chromium
$env:GT_BROWSER_TESTS = "1"
python -m unittest -v tests.integration.test_dashboard_browser
Remove-Item Env:GT_BROWSER_TESTS
```

On macOS or Linux, use `GT_BROWSER_TESTS=1 python -m unittest -v tests.integration.test_dashboard_browser`
after installation. Without this flag the default suite discovers and skips
these checks. The backend and launcher have no Playwright dependency.
