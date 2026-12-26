# How it works

The client needs three distinct services. The platform service provides local
connection settings and locally issued credentials. The binary game service
returns account and initial game responses. The CDN reads preserved content from
disk. The server code does not make outbound network connections.

```mermaid
flowchart LR
    C[Android test client] -->|HTTPS 10500| P[Platform configuration and local guest issuer]
    C -->|Binary TLS 10100| G[Game packet transport]
    G --> B[Bootstrap session and route handlers]
    B --> A[Local account store]
    P --> A
    A --> D[(SQLite)]
    B --> T[Empty templates and external bootstrap data]
    C -->|HTTP 18080| R[Read-only resource server]
    R --> M[Preservation manifests and resource files]
    H[Local health client] -->|HTTP 17657| G
```

## Launcher and dashboard startup

Both desktop launchers use the controller in
[ui.py](../guardian_tales/launcher/ui.py). Windows starts it directly.
The [macOS launcher](../experiments/macos-launcher/preview.py) subclasses it
to customize device discovery, session handling and updates. Shared Play and
Setup controls live in [layout.py](../guardian_tales/launcher/layout.py),
with feedback and file pickers in [dialogs.py](../guardian_tales/launcher/dialogs.py).

[profiles.py](../guardian_tales/launcher/profiles.py) reads the region marker,
resolves profile paths and loads the platform-specific session and settings.
[setup.py](../guardian_tales/launcher/setup.py) handles content and save transfers.
[session.py](../guardian_tales/launcher/session.py) manages the running services,
local certificates and bridge lifecycle. [startup.py](../guardian_tales/launcher/startup.py)
provides startup errors, recovery actions and port checks.
[mumu.py](../guardian_tales/launcher/mumu.py) discovers Windows instances and
installs the [selected APKs](../guardian_tales/launcher/packages.py). Both
launchers use its build checks and Android game launch code.

The Windows and macOS launchers start the backend and resource server.
The backend starts its own dashboard. Developers can also start the standalone
dashboard with `inventory-panel`. The two dashboards serve both game modes and
inventory pages. They use different home pages and initialize inventory at
different times. The diagram shows the default ports.

```mermaid
flowchart TD
    L[Windows or macOS launcher] --> G[Game and platform backend]
    L --> R[Resource server]
    G --> W[WebPanel on 17658]
    CLI[inventory-panel command] --> I[InventoryServer on 17661]
    W -->|First inventory request| P[InventoryProvider per server]
    I -->|Before opening the browser| P
    P --> E[Catalog and editors]
    E --> A[Inventory routes]
    A -->|Preview| M[(In-memory copy)]
    A -->|Save edits with exclusive access| D[(Working SQLite save)]
```

[InventoryProvider](../guardian_tales/inventory_panel/startup.py) serializes
initialization. Concurrent first requests share one application. If a step
raises, a later request can retry it. Successful reader setup is retained
even if loading the catalog fails. Closing an unused preview does not load
the inventory.

[Shared HTTP code](../guardian_tales/panel_common/http.py) binds to loopback,
serves registered pages and assets, and checks the origin and media type of
edit requests. The game mode and inventory handlers choose routes, request
size limits and validation rules. The equipment preview works on a separate
SQLite copy in memory. Closing the dashboard discards that copy.

## Dashboard frontend

The [layout](../guardian_tales/panel_common/static/layout.html) loads one editor
module and the service menu. The browser resolves ES modules directly. Adding
a script requires an explicit public URL in the [mode](../guardian_tales/web_panel/routes.py)
or [inventory](../guardian_tales/inventory_panel/routes.py) registry. Both
servers use the same URLs, including on the equipment preview page.

| Module | Responsibility |
|---|---|
| [shell.js](../guardian_tales/web_panel/shared/shell.js) | Navigation, density, search controls and item hints |
| [backend.js](../guardian_tales/web_panel/shared/backend.js) | Service status, certificate dates and service controls |
| [ui.js](../guardian_tales/web_panel/shared/ui.js) | Notifications, confirmations, pending edits and saved filter preferences |
| [api.js](../guardian_tales/web_panel/shared/api.js) | Uncached reads and JSON writes. Editors interpret the HTTP response and decide how to handle conflicts. |
| [save-access.js](../guardian_tales/inventory_panel/static/shared/save-access.js) | Inventory access checks on focus, timers and visibility changes. Editors can invalidate a pending check when saving or loading a different snapshot. |

The [Tower gallery](../guardian_tales/web_panel/towers/boss-gallery.js) and
[Colosseum picker](../guardian_tales/web_panel/colosseum/picker.js) read the
current selection from their editors. Equipment uses [one renderer](../guardian_tales/inventory_panel/static/equipment/art.js)
for the grid, detail pane and dialogs. [Mastery presets](../guardian_tales/inventory_panel/static/mastery/presets.js)
store target levels and budget in the browser. The editor previews the resulting
allocation and submits the same serialized draft only when the user applies it.

The [asset test](../tests/integration/test_dashboard_assets.py) follows registered
scripts, stylesheets and lazy imports from rendered pages. Run the
[browser checks](../tests/README.md#dashboard-browser-checks) to
exercise the controls and verify that modules execute in Chromium.

## Android client versions

[versions.py](../guardian_tales/content/versions.py) maps each supported game
version to a `ClientBuild`. Its distribution owns the Android package, app ID,
region names, service key, time zone and CDN channel. The Android version code,
resource build and optional compatibility settings belong to each release.
The launcher version is independent of these game versions.

The importer reads the game version from `assetbundle-version` and matches each
APK by package and version code. The base APK must also declare the matching
version name. The KR importer checks the corresponding `Offline_<version>`
snapshot, including its resource version and CDN path. Both desktop launchers
keep one save per region. Switching builds within a region keeps the same profile.

### Adding another KR build

1. Confirm the game version, APK package and code, resource build and offline
   snapshot against the supplied client. Add a `CLIENTS` entry using the Korean
   distribution. Keep the resource build as a string, including leading zeroes.
   The game version must be unique across distributions because the resource
   folder identifies the client by version alone.
2. Review the static table layout, KR response framing, regional release rules
   and optional compatibility settings. Enable derived Orbital floors only for
   verified catalogs. The pickup collaboration ID selects a specific supported
   event. Guild War and Expedition unlock thresholds and solo dungeon limits
   are gameplay policy and stay independent of the installed version.
3. Keep the existing entries and the legacy default. `KR_VERSION` is the fallback
   for an empty or incomplete KR profile. Installed clients use their manifests.
4. Add the build to the [contract tests](../tests/content/test_versions.py),
   exercise a real import with the matching APKs and check both profiles.
   Record device results separately from synthetic tests in the
   [KR compatibility notes](korean-client.md).

## Preparing gameplay catalogs

During content import, [dump_import](../guardian_tales/content/dump_import.py)
reads the selected build's tables and passes them and the client version to
[build_catalogs](../guardian_tales/content/dump_catalogs.py). That function
controls generation order and supplies a single JSON writer. The writer adds
client identity only to catalogs that request it. These files are separate
from the runtime cache described below.

- [Hero catalogs](../guardian_tales/content/dump_heroes.py) share training
  experience thresholds with hero knowledge and use playable heroes for summons.
- [Equipment catalogs](../guardian_tales/content/dump_equipment.py) cover
  weapon upgrades, jewels and relic options.
- [Mission catalogs](../guardian_tales/content/dump_missions.py) classify
  rewards for challenges, beginner missions and the Festival shop.
  The game handlers can still import the challenge and shop helpers from
  `dump_catalogs`.

## Static data after a restart

When the game checks for updated data, the backend evaluates the current calendar,
mode selections, account-specific item definitions and lobby notice. It stores
each prepared overlay under `<data-dir>/static-cache/`, with one file per
transformation. An entry matches the exact input bytes, transformation settings
and backend implementation. The stored response bytes and client checksum are
verified together before reuse. The first request prepares missing entries.
An unreadable or damaged cache entry is rebuilt on demand. The cache directory
is disposable and can be excluded from save backups.

The standard-library reader handles static data on its own. Installing the
optional `static-data` extra enables native LZ4 decompression after block
validation. Older supported block layouts use the Python reader. The encoder
produces the same on-wire data with either installation.

When building the lobby settings report, the mode readers share one read-only
index of the verified stock tables. Its key is the full compressed catalog.
Custom Raid lineups use their own published tables. Each report still reads
the current mode settings and account progress.

[Guild Raid](../guardian_tales/modes/guild/guild_raid.py) handles menu and
battle requests. The [catalog reader](../guardian_tales/modes/guild/raid_catalog.py)
validates seasons, saved selections and static manifests. The web panel and
`raid-season` command use the same [selection code](../guardian_tales/modes/guild/raid_selection.py).
Under the selection lock, it checks the requested revision, asks the
[static data builder](../guardian_tales/modes/guild/raid_static.py) to publish
the new tables, then atomically replaces the selection file.

On first opening the web inventory, the panel uses the same verified item
definitions for display and for the equipment picker. The picker follows the
stock evolution chains even when the save has local item variants.

## Package map

The backend lives in [guardian_tales/](../guardian_tales/). Use the package that
owns a feature when writing new code. For example, import `ReferenceData` from
`guardian_tales.content.reference`. Existing code can import the same class
from `guardian_tales.reference`.
Both `python -m guardian_tales` and the installed `gt-local` command expose the
same subcommands.

| Package | What belongs here |
|---|---|
| [core](../guardian_tales/core/) | Integer validation, numeric bounds and atomic file publication |
| [runtime](../guardian_tales/runtime/) | Game and platform listeners, packet framing, sign-in dispatch, service control, Android bridge, TLS certificates and developer commands |
| [launcher](../guardian_tales/launcher/) | Shared session, setup, release lookup and update preview. The [macOS launcher](../experiments/macos-launcher/) supplies its own bundle installer and emulator integration. |
| [accounts](../guardian_tales/accounts/) | SQLite account persistence, snapshot import, profile cards, portraits and badges |
| [administration](../guardian_tales/administration/) | Optional test pins and Head Hunter |
| [content](../guardian_tales/content/) | Content packs, reference data, static table decoding and encoding, prepared static-data cache and the manifest-backed HTTP resource server |
| [campaigns](../guardian_tales/campaigns/) | Story stages, interactions, unlocks, quest rewards and campaign completion |
| [heroes](../guardian_tales/heroes/) | Hero equipment slots, evolution, Myth, awakening, blessings, resets and training |
| [inventory](../guardian_tales/inventory/) | Inventory capacity, item protection and removal, weapons, relics, jewels and merch |
| [teams](../guardian_tales/teams/) | Party members, formations, presets and slot ordering |
| [rewards](../guardian_tales/rewards/) | Mission claims, challenges, hero knowledge, passes, festivals, stamina and attendance |
| [summons](../guardian_tales/summons/) | Hero and weapon draws, wishlists, selection and payments |
| [settlement](../guardian_tales/settlement/) | Village activities, basecamp harvest and guardian mastery |
| [lobby_ui](../guardian_tales/lobby_ui/) | Lobby reads, notices, artwork and the active configuration report |
| [modes](../guardian_tales/modes/) | [Tower levels](../guardian_tales/modes/tower_levels.py), Classic Co-op and Colosseum, plus dedicated packages for [guild modes](../guardian_tales/modes/guild/) (Raid, DKA and Guild War), [Expedition](../guardian_tales/modes/expedition/), [Kama-ZONE](../guardian_tales/modes/kamazone/), [Orbital Lift](../guardian_tales/modes/orbital/) and [Tetis](../guardian_tales/modes/tetis/) |

The web dashboard uses [web_panel](../guardian_tales/web_panel/) for game modes,
[inventory_panel](../guardian_tales/inventory_panel/) for the inventory editor
and [panel_common](../guardian_tales/panel_common/) for shared HTML, HTTP
handling and artwork. Packaged account templates and scripts live in
[templates/](../guardian_tales/templates/).

### Shared helpers

Use `core.validation.integer(value, maximum, minimum)` for strict integer
checks. It rejects booleans. Some mode-specific validators accept different
arguments, so keep their calling conventions. Shared bounds live in
`core.limits` and currency identifiers in `inventory.currencies`.

Use `content.static_tables.source_tables` for the shared read-only catalog.
Editors that need mutable lines use `records(decode(body))` from the same
module. Selection overlays use `content.static_cache.selected_static_seed`.
Use `core.atomic` for atomic writes and replacements.

Village, Raid and DKA still export their original helpers for compatibility.
The [dependency check](../tests/core/test_dependencies.py) in the core test
group checks direct module-level imports for cycles. It also checks named
`from` imports of shared helpers through those game modes in any scope,
including functions and conditional blocks. Deferred imports do not add
edges to the startup graph. Dynamic imports are outside this check.

## Game request dispatch

[BootstrapSession](../guardian_tales/runtime/bootstrap.py) checks the packet
header, registered route and JSON body before enforcing the sign-in requirement.
The [route tables](../guardian_tales/runtime/bootstrap_routes.py) define which
requests are registered, which can run before sign-in and which local handlers
are read-only. The [JSON helpers](../guardian_tales/runtime/api_json.py) decode
request bodies and preserve the sequence ID in replies.

[Game mode dispatch](../guardian_tales/runtime/mode_dispatch.py) runs in two
steps around the imported account checks. Dispatch order matters when more
than one handler knows a route.

1. Account previews and local handlers run first. This includes live collection
   reads, even when an imported snapshot has saved collection data.
2. An imported account applies its operation and campaign checks. A preserved
   startup response takes precedence over later handlers, even when it is an
   empty object. Only a missing response permits dispatch to continue.
3. The remaining game modes and lobby run before account actions and reads.
   The session retains pending pushes and the last Colosseum opponents.
4. [Static responses](../guardian_tales/runtime/static_response.py) apply
   content overrides in order, then prepare the KR wire format when required.
   Server information, announcements and sign-in retain their own response
   formats. Unsupported operations still raise a packet error.

[Account actions](../guardian_tales/runtime/account_actions.py) receive the
request body and a callback that resolves the operation ID only when required.
Retries use the same request epoch and sequence number. Only `UNHANDLED` permits
fallback to account reads. A JSON null result is a completed action.

## Account lifecycle

[GuestStore](../guardian_tales/runtime/guest.py) owns the local identity, regional
clock and request epoch. Reconnecting reuses the saved epoch. A fresh sign-in
starts a new one. The connection's sign-in flag and queued messages belong to
its BootstrapSession.

1. The database creates one local UUID and an empty account template.
2. Platform sign-in/sign-up issues credentials from this instance's own signing
   key. Incoming provider tokens are shape-checked and discarded, not forwarded.
3. Game sign-in reports `NeedPrologue=true` until the prologue selection is saved.
4. The client creates its temporary prologue party from its embedded data.
5. `/auth/sign-up/v2` saves the name, avatar, voice selection and starting weapons,
   creates one knight, and returns the local account identity.
6. A later sign-in reports `NeedPrologue=false`; account reads recover the stored
   character. Repeating the identical completion does not duplicate equipment.

All sessions map to this one local account. The credential implementation is an
interoperability mechanism, not multiuser authentication or authorization.

## Persistence

The [JSON snapshot importer](../guardian_tales/accounts/snapshots.py) accepts
the original European 3.57.0 format. Launcher save ZIPs follow a separate path.
[Snapshot validation](../guardian_tales/accounts/snapshot_validation.py) checks
the profile, startup responses and stage progress before the importer creates
the destination directory. The importer builds a temporary SQLite database under
the state lock and publishes it only if `server.sqlite3` is still absent.
[Snapshot routes](../guardian_tales/accounts/snapshot_routes.py) lists the
required startup reads and the operations available to imported accounts.
The original `accounts.snapshots` imports remain available to runtime callers.

[AccountStore](../guardian_tales/accounts/account.py) calls the
[schema helpers](../guardian_tales/accounts/schema.py) to create tables in
order and prepare the saved profile. The store commits before checking story
unlocks. An offline editor binding with `initialize=False` skips all three steps.
The [dispatch tests](../tests/core/test_dispatch.py) exercise these boundaries
using in-memory databases.

Game requests and offline editors use the same `AccountStore` methods.
[The account router](../guardian_tales/accounts/routes.py) lists the supported
endpoints and handles requests that reach `AccountStore.read`. The store passes
itself to the [stage](../guardian_tales/campaigns/stages.py),
[quest](../guardian_tales/campaigns/quest_progress.py),
[tutorial](../guardian_tales/campaigns/tutorials.py),
[training](../guardian_tales/heroes/training.py) and
[initial reward](../guardian_tales/rewards/initial_claims.py) handlers.
Each handler uses the caller's connection and keeps its own transaction and
retry checks.

The backend owns one SQLite connection on the asyncio event-loop thread. Profile
JSON, prologue selection, local identity/secrets, attendance claims, the active campaign stage and diagnostic
counters are stored in separate tables. Successful mutations use transactions.
Known schema migrations repair only the specific older prototype state they
recognize; unknown legacy edits are not silently overwritten.

Attendance uses a UTC date ledger. Repeating a claim on the same date returns the
saved state. A catalog reward must resolve entirely to supported asset balances
before the transaction changes the profile or records the claim. Item/random
rewards are rejected until their inventory behavior exists.

## Incomplete operations

Unknown game routes close the connection instead of returning invented success.
Unknown platform routes return HTTP 503. The client can show a connection error
at these boundaries. Initial empty read responses do not imply working shops,
guilds, summoning, missions, progression or battle validation.

## Campaign and training

The examples below describe the initial guest flow. For imported or completed
saves, see the [campaign and chapter checks](reference-data.md#main-story-and-completed-campaign-testing).

The first chapter query returns an empty progress string for each of its seven
stages. The native client constructs a `StageProgress` per entry and accepts an
empty string as initialized empty stores. An absent entry instead produces a null
progress object and blocks the entry UI.

The original entry fallback covers Inn. An optional story catalog provides each
supported stage's clear prerequisites, stamina cost and quest IDs. Eligible
successors receive only the opened flag; the first entry consumes the configured
stamina, from charged stamina first and reserve second, and sets the unlocked
flag. Reentry does not charge again. The profile and active-stage switch commit
together, so a failed write cannot leave spent stamina with the old/new session
out of sync. Stage progress is queried by stage ID, preserving separate stores.
Chapter reads include the latest user progress to refresh newly earned openings.
Quest 27 and its observed early checkpoints are
saved in `UserProgress`; neither operation marks the phase cleared. The native
quest callbacks update their own in-memory quest objects, so their responses do
not send a second copy of `UserProgress`.

Other configured stages accept only their catalog quest IDs for registration.
The early main-quest checkpoint handler can operate in the active configured
stage, retaining its sequential/no-reward scope. These shared entry/quest
operations do not implement a later stage's combat, pickups or completion rules.

Purple coins, star pieces, named items and known defeated monster handles have per-stage
receipts. Their native progress stores are encoded as version 2: a store count,
category IDs, byte-indexed boolean bitmaps, signed 32-bit integer overrides and
a trailing `StonePieces` byte (currently zero). Repeated or overlapping requests do not repeat grants.
Named item receipts retain their inventory IDs across restart. The monster drop
rule is provisional; see [status](status.md) before relying on its economy.

The first phase's clear exit requires an active stage, quest checkpoint 4 and the
glove chest receipt. A transaction saves its cleared flag, completion telemetry
and one 50-free-gem grade claim, then removes the active stage session. Retrying
the same completion after restart returns the saved progress without another
reward. This phase has no configured `StageSpec.Rewards` or `FailRewards`; its
grade reward is separate. The observed post-clear tutorial ID 200 is persisted
once and returned in `UserProgress` so the client's resource handler sees it.
Additional configured clear exits use their own external completion catalog.
They require saved encounter markers in an active unlocked stage and commit the
clear receipt, telemetry, earned openings and session cleanup atomically. Retry
does not remove a later active stage. This path preserves balances and quests;
additional clear rewards are not inferred from Inn's grade reward.
The world-map acknowledgment 2019 also requires Inn cleared. Thirty-two passive
help popups, including summons help 1003 and mission-book help 1007, can be
recorded after local account creation independently of campaign or training.
These catalog entries have no start/move scene, actions or start/end conditions.
Only requested IDs are saved, with no system unlocks or rewards. Mixed tutorial
batches are validated before any acknowledgment is saved.

An optional tutorial catalog supplies the remaining known IDs. Their completion
markers can be stored after Inn is cleared. This records the client's UI state;
the handler does not execute tutorial actions, award items or alter quest/stage
state. Gameplay operations retain their own validation and persistence rules.
Unknown IDs and malformed catalogs are rejected before flags change.

The next tutorial sends `/user/add-character-experience` with a character-ID
dictionary of experience deltas. With an external training catalog, owned knights
without limit breaks or blessings can reach any listed level within the saved
story cap. Batches share one experience balance and are validated before any
mutation. One transaction saves the character totals, balance, spending counter
and request receipt. Costs are data, not individual allowlisted amounts.

Request receipts use the packet sequence ID within a persisted client request
epoch. `Reconnect: true` retains that epoch; a fresh sign-in starts another, so
a new request can legitimately spend the same amount or reuse a sequence ID.
Replays return current state without spending again. After a fresh session, a
matching completed request is recognized only when its proposed new target is
invalid; this cannot infer every ambiguous replay across a fresh client launch.

Imported accounts use a separate, opt-in free training implementation and
`imported_character_training_requests` receipts. Matching external public data
supplies the hero IDs, myth variants, XP thresholds and the story/break/blessing/
myth cap calculation. Positive deltas within that cap update owned hero XP and
the applied-experience record without touching any asset amount or spending.
The profile and receipt commit together; a replay returns current resources,
while a new identity may legitimately apply the same delta again. No cost-based
retry inference or tutorial marker is shared with paid knight training. Exact
`Experiences` requests are admitted by the imported-account mutation guard only
into this separately validated policy; missing configuration still rejects.
Without the catalog, the original one-time 37-point tutorial remains available.

## Missions and lobby reads

[Beginner mission claims](../guardian_tales/rewards/beginner.py) accept
batches of up to 512 IDs after the prologue. With native definitions, the
handler validates the IDs, checks each distinct mission and skips completed
or ineligible entries. It saves earned rewards and the corresponding
`GuideClaimed` bits together. Without those definitions, the fallback covers
Inn, knight level 2, ten stamina spent and configured summon milestones.
The fallback checks eligibility for the whole batch before granting rewards.

Challenge claims use `(group_id, step)` reward receipts and the integer
`ChallengeClaimed` map. The no-catalog fresh-account fallback grants only group
200's first step for the saved knight. The fresh catalog extends this to
configured hero-count, draw-count and lifetime-gold conditions. Imported
accounts require a separate pinned-client catalog with verified native progress
types and reward storage. `imported_challenge_baselines` records existing
official claim markers without paying their rewards again. Later local claims
must have contiguous receipts above that baseline, never an implicit rebase.
The next-step route grants one eligible step per group; the all-step route grants
all consecutively earned steps based on the same saved progress snapshot.
New assets, stackables or unowned single cosmetics, claim markers, inventory
counter, revisions, baselines and request receipts commit atomically. Replays
return frozen notices and current resources; other mission families remain
separate contracts. See [external policy](reference-data.md#challenge-reward-steps).

`/ad/init-inbox` is a parameterless compatibility read. Its callbacks open the
inbox while the global resource handler applies the returned saved `UserRecord`.
It preserves the existing local ad state and does not create rewards or implement
ad viewing/claims.

[`/summon/enter` and `/summon/on-event`](../guardian_tales/lobby_ui/lobby.py)
use the installed hero and weapon selection catalogs. The client compares
checksums before reloading the available selections. An active local pickup
changes the checksum on both routes, sets `IsActiveEvent` on entry and
supplies the pickup data on the event read. Entering the menu does not draw
a hero or weapon.

The automatic `/user/exchange-summon-pickup-ticket` check returns current
`UserShop` plus empty
`ExchangeSummonPickUpTickets` and `ExchangeCollaborationPickUpTickets` dictionaries.
Regular/selectable inventory tickets are a separate resource and remain intact.
For imported accounts, the explicit local preservation policy retains valid
pickup/collaboration coupon counters, including positive amounts, without
processing conversions or expiration. No currencies, items, shop revision or
coupon amounts are changed. This permits the automatic scene-entry check while
actual redemption remains unsupported. Fresh local accounts still require empty
coupon maps. Malformed counters and unexpected parameters are rejected.

## Co-op Expedition and Rift

The Book of Contents reads `/coop-expedition/enter` and `/rift/enter`
before loading its tabs. Early checks confirmed that a placeholder response
let the client reopen the menu on an imported save. That check established
menu access only.

The [Co-op Expedition room guide](coop-expedition-private-room.md) covers
role presets, private rooms, stage eligibility and the optional solo battle.
These teams are separate from [Normal Expedition’s three-party presets](reference-data.md#expedition-multi-party-presets).
Resource Dungeons and Event Rift also have independent preset groups.

## Orbital Lift

`/tower-infinity/enter` is another authenticated, parameterless read. Its native
entry callback reads a top-level `TowerInfinity` object and assigns it to the
client's progress before transitioning. The handler returns the current saved
`UserProgress.TowerInfinity` object under that exact key, retaining signed floors
and legacy `Formation` without migrating presets. Missing or invalid saved floor
data is rejected without repair. It performs no writes, floor advancement or
rewards. Formation changes and stage end remain unsupported; stage loading has
the separate guarded trial described below.
The request builder, callback and legacy formation fallback were inspected
statically; the original response was not captured. The APK subsequently completed
entry and reached the ranking query with the full saved profile unchanged.

`/tower-infinity/get-rankings` is an authenticated, parameterless read returning
`{"Rankings":[]}`. Its native callback reads that exact key, and the list view
uses the list's count. An empty array is therefore required rather than a missing
or null list. This is an empty local leaderboard with no copied official entries,
invented self-rank, rewards or database writes. Unexpected parameters reject.
The separate personal-ranking query remains unsupported. After reload, health
recorded a successful APK ranking query, and the owner proceeded to stage entry.

`/tower-infinity/start-stage` accepts exactly integer `floor` and `presetId`.
Its native success callback ignores the response body and starts the existing
client floor spec with the selected preset. The experimental handler validates
sign-in, completed prologue, a matching external floor catalog, the local
saved-floor limit and a preserved party preset with owned characters/equipment
before returning `{}`. It writes no attempt or profile state and grants no
rewards. Repeating or reconnecting the request therefore spends nothing and
does not advance progress. Formation saves and opt-in progress-only results use
separate handlers. The original
start response was not captured. The APK subsequently loaded the phase, and the
owner confirmed defeat followed by return to the menu. No end-stage request was
observed in that trial; the full profile and draw receipts remained unchanged.
That loading trial did not establish victory progression or rewards. The later
opt-in no-reward completion contract is documented in the
[reference guide](reference-data.md).

`/tower-infinity/save-formation` is a separate authenticated deployment mutation.
The 3.57.0 client sends four ordered `Positions` on a 20-cell grid. Only the
legacy `UserProgress.TowerInfinity.Formation.Positions` and progress revision
change, with an atomic retry receipt. The native success callback copies those
positions locally. Current `UserProgress` is also returned; delayed retries
cannot overwrite later saved deployments or floor progression. Other formation
maps, party/preset definitions, heroes/equipment and rewards are untouched.

## Party presets

[Preset handlers](../guardian_tales/teams/presets.py) coordinate selection,
saving and deletion. [Slot rules](../guardian_tales/teams/preset_slots.py)
define roster limits, creation order and mode-specific slot counts.
[Preset groups](../guardian_tales/teams/preset_groups.py) read and write saved
teams and validate ownership. Raid and Orbital Lift allow players to edit and
select existing teams beyond the creation limit for new slots.

See [preset slots and ordering](reference-data.md#preset-slots-and-ordering)
for the complete mode table, including separate Rift, Event Rift and Unexplored
Expedition teams. The examples below cover selected request paths.

`/preset/set-selected-preset` accepts exactly integer `PresetId`. The native enum
uses width-100 ID ranges: `InfiniteTower` is `[400,500)`, and the shared
`GuildRaidAndConquest` selection uses `[700,800)`. Only existing saved definitions
with owned heroes/equipment are selectable. One transaction changes only that
mode's `User.SelectedPresetId` field and `User.Cas`, then stores a
session-epoch/sequence request receipt. No-op choices
leave the revision intact; retries return current `User` without undoing later
choices. Reusing a request identity for another ID rejects, and a failed receipt
write rolls back the profile update. Preset definitions, current party, character
progression/equipment, independent mode pointers and inventory remain unchanged.
Raid and Orbital definition writes are described below.
The original response was not captured. The APK selection subsequently succeeded;
its saved receipt, pointer and revision matched, with unrelated state preserved.
Raid selection was tested through the protocol against an in-memory clone of
the actual account; its first post-fix APK change remains unverified.

Normal Tower, Heavenhold, the six Towers of Horizon and Hero Towers share
party preset type 5. The six slots (500–505) use `User.SelectedPresetId.Tower`.
Saving, editing, applying, reordering and deleting teams preserve the separate
`InfiniteTower` selection for Orbital Lift. The packet tests cover these operations
and reloading the saved group after reconnecting.

DKA uses type 13 with seven slots (1300–1306) and an independent
`GuildPunchKing` selection. Apply uses the shared party preset save transaction.
Deleting the selected team clears only the DKA pointer.

Expedition stores three parties per preset in `UserMultiPartyPreset`. **Change
Order** inside a preset saves the parties through `/preset/set-multi-party-preset`.
The server matches metadata by party ID and checks the leader after ordering.
Reordering complete slots uses `/preset/reorder-preset` with type 9.
[Expedition request and persistence rules](reference-data.md#expedition-multi-party-presets)

Preset saves, deletes and selections return a compact `User`
resource containing only `Id`, `Cas` and the complete `SelectedPresetId` map.
Native `NetResMediator.HasMyResource` requires the owner ID. `User.Apply` retains
absent scalar fields and guards hero/inventory parsing on property presence;
its selected-mode map uses replacement semantics, so all mode pointers are
included. The full current `UserPartyPreset2` group is still returned for save,
creation and deletion, since the client replaces the preset dictionary. The
saved profile and transactions are unchanged. This avoids transferring and
reprocessing unrelated heroes/equipment on each small preset action. Cloned
actual-account response/encoding measurements passed; APK latency and compact
resource handling remain pending reload and reconnect.

### Stamina refresh during selection

The observed `/user/charge-stamina` failure was a separate parameterless natural
recharge request. Its local policy mirrors the native client arithmetic: below
`MaxStaminaDefault + MaxAdj`, credit due ticks from `NextCharge` at the configured
minute interval, clamp the balance and advance the saved anchor by elapsed ticks.
One transaction stores the charged amount, next anchor and incremented account
revision. The persisted anchor makes repeated requests idempotent for already
credited ticks, while later requests can earn newly elapsed ticks. Future/null
anchors and full/over-cap balances are no-ops. Seven-digit .NET fractions are
preserved without granting an early tick. The response returns current `User`;
reserve stamina, spending, gems, purchase counters and presets remain unchanged.
The original official response was not captured. The APK recharge subsequently
succeeded; the saved balance/timer and later selection revisions matched their
expected changes, with unrelated profile and captured reads preserved.

### Saving and deleting single-party presets

`/preset/set-presets` saves one single-party preset with `PartyPreset` and a
Boolean `SetSelected`. The native party serializer includes ID/name/order/members;
nullable character equipment fields are omitted and normalize to unequipped
slots. The handler validates the existing mode ID, preserved order, bounded name,
distinct owned members and owned equipment. Empty nonselected teams can be stored,
but selection/entry still require a nonempty team. It returns the full current
`UserPartyPreset2` group and compact current `User` selection, retaining other presets.

`party_preset_state` holds the current group; the original imported startup seed
remains unchanged. Preserved reads overlay that group so later menus, selection
and stage loading resolve edits after reopening. The group revision increments
only for a changed definition. An optional changed selection increments `User.Cas`;
the profile's hero/equipment/inventory fields remain unchanged. Group, optional
selection and `preset_edit_requests` receipt commit together. Retries return
current state and cannot restore an earlier definition. The APK save succeeded;
its receipt matched the saved definition and selection with unrelated state intact.

For Orbital Lift, `/preset/delete-preset` accepts one saved `PresetId`. It removes only
that definition and increments the group revision. If selected, the local policy
clears the Orbital pointer to zero and increments `User.Cas`, leaving replacement
selection to the client. The group, optional profile update and
`preset_delete_requests` receipt commit atomically. Replays return current state;
new requests for missing/ambiguous IDs reject. Full `UserPartyPreset2.Presets`
replaces the client's dictionary, as established by native model inspection.
The original official response was not captured. The APK deletion subsequently
succeeded. Its receipt and group/profile revisions
matched, with remaining definitions, unrelated profile data and earlier receipts
unchanged.

The Apply button also sends `/preset/set-presets` with `SetSelected=true`. An
observed pending request targeted an unsaved ID with `Order=999`, matching the
native empty-slot builder. For matching static data, the backend raises the
Orbital limit from five to 15 through `PresetCountS3[3]`. Creation and
reordering use that count. Older installations can supply a count through
`orbital_preset_catalog.json`. Raid and Guild War share IDs 700–729 and
the `GuildRaidAndConquest` selection. New teams follow the highest saved
order in their mode. Creation, optional selection and the edit receipt
commit together. [Slot counts and ordering](reference-data.md#preset-slots-and-ordering)

Old save retries cannot resurrect a deleted team; old delete retries cannot remove
a recreated team. The APK subsequently persisted two creations and two deletions;
their history reproduced the current group, selection and revisions with unrelated
profile and captured reads intact. The expanded range is covered by backend tests
for creation, selection, reordering and stage entry.

## Village harvests

`/lobby-village/harvest-all` collects configured gold and soul-point production
from the preserved village. Inn production uses separate saved resource clocks
and manufacture levels; ready facilities use saved `EndTime`, public effect
periods/storage and owned follower rarity/specialization bonuses. Native generic
metadata resolves the response notices as `List<ItemPlaceholder>`. The original
official response was not captured. Minimum intervals and capacity consumption
are explicit local policies described in the [experiment](official-save-experiment.md).

`village_state` holds current village clocks without changing its imported seed.
Preserved village entry overlays that state after reopening. One transaction
stores credited asset balances, village clocks, both revisions and a
`village_harvest_requests` receipt. Replays return frozen notices with current
models, even without a catalog, and never grant again. No-op receipts do not
change revisions. Full resources retain clocks; other eligible resources can
still be collected. The APK collection succeeded: its gold receipt, balance,
advanced clock and revisions matched, with full soul points and unrelated state
retained. The subsequent failure was the base-camp collection request.

`/lobby-village/harvest-basecamp` acknowledges collection from the owned,
upgraded Guardian Base Camp with an empty `AddedItems` list. An eligible
collection advances the building's `EndTime` and the village revision in the
same transaction that records the request. Replays return current user and
village state, including when the receipt predates reward-free collection.
The account profile is read-only on this route. The inventory panel can edit
mastery independently. Regular village harvests use their own clocks and rewards.

## Resource boundaries

The CDN accepts only files listed under `resources/files/` in preservation
manifests. URL aliases normalize the known version prefixes; later roots overlay
earlier ones. It supports ETags, conditional reads, HEAD and one explicit byte
range. It does not decrypt the content, download missing files, or compare every
file's bytes to its manifest SHA-256 while serving.

Private emulator routing, rootfs provisioning and SDK cache restoration are
installation-specific tooling outside this repository. See
[client integration](client-integration.md) for how the prepared test differed
from simply starting this Python backend.

## Local browser panels

The [backend panel](../guardian_tales/web_panel/server.py) and the
[standalone inventory server](../guardian_tales/inventory_panel/server.py)
share the dashboard. The standalone server subclasses `WebPanel` and opens
Inventory by default. Both use `guardian_tales/panel_common/` for loopback
HTTP checks, response headers, layout rendering and sprite decoding.

The [dashboard guide](dashboard.md) describes the user controls. When
debugging an edit, check which state it changes.

| State | Examples | What to check |
| --- | --- | --- |
| Reference directory | Raid and DKA selections, Tower levels and boss overrides, Orbital Lift boards | Use the same references for the server and editor. Restoring a save leaves these overrides in place. |
| Account database | Inventory, profile, Colosseum practice library, Orbital Lift progress, Tetis training | Confirm the active profile before editing. Stop the game backend for inventory writes. |
| Browser storage | Saved Guardian Mastery plans | Use the same browser profile and dashboard origin to reopen a plan. Applying a plan writes the allocation to the account. |

### Game modes

The backend serves the mode registry in `guardian_tales/web_panel/routes.py`.
Each mode owns its Python adapter, HTML view,
stylesheet and browser module in one directory. Modes with CLI selectors
share the corresponding domain functions. The shared directory contains the page layout, navigation
styling and browser helpers. Register a mode once in `MODES` to expose its page,
navigation link, static files and GET/POST API. Register fixed artwork URLs in
`MEDIA`. Raid portraits use the frame names in the local monster table. The
shared artwork reader caches decoded sheets and requested PNGs from the
imported bosses and UI atlases.

The [Colosseum adapter](../guardian_tales/web_panel/colosseum/adapter.py)
uses the inventory application to resolve owned equipment for practice teams.
The [lobby handlers](../guardian_tales/modes/colosseum.py) keep formation
changes, retry receipts and the lobby read in one transaction.
[Formations](../guardian_tales/modes/colosseum_formations.py) store attack
positions per preset and keep a separate defense snapshot. Editing the
dashboard library leaves both in-game formations intact.
[Practice battles](../guardian_tales/modes/colosseum_practice.py) use the
dashboard library to build three opponent cards on refresh and validate
starts against current or previously served lineups.

### Inventory

Each tab has a folder under `guardian_tales/inventory_panel/static/` containing
its `view.html`, `panel.css` and `panel.js`. Equipment also owns its option
controls. The `shared/` folder holds the page layout, inventory stylesheet,
tile helpers and quantity editor. Register a tab in `inventory_panel/routes.py`
to add the page, navigation link and browser assets. This registry maps public
URLs to files, so bookmarks and browser imports are independent of disk paths.

[`inventory_panel/http.py`](../guardian_tales/inventory_panel/http.py) handles
HTTP requests. [`application.py`](../guardian_tales/inventory_panel/application.py)
constructs the catalog and editors for the selected database. The editors
use `game_save.py` for working-save access. `preview.py` handles the separate
in-memory inventory preview.

The [custom weapon editor](../guardian_tales/inventory_panel/custom_weapons.py)
binds a copy to a base weapon and appearance in `custom_weapon_copies`.
The [inventory definitions](../guardian_tales/inventory/custom_weapons.py)
reconstruct the appearance and Item Knowledge rarity links from that binding
and the native catalog. The original game files stay unchanged.
