# Running Global 3.58.0 from source

This branch accepts the Global Google Play package `com.kakaogames.gdts` for the European service, version **3.58.0 (433)**, alongside **3.57.0 (431)**. Each launcher profile serves one build. The APK set, resource dump and installed emulator package must match. The published 3.57.0 launcher and Drive pack still apply to the older build.

## Windows launcher

1. If you already play locally, stop the old session and choose **Setup → Local account → Export save ZIP**. Keep the ZIP for the new profile. Leave your original launcher profile in place.
2. From a checkout of this branch, start the source launcher in its own profile. The example uses Python 3.12 with Tk, the dump importer dependencies and the optional dashboard artwork readers. For a fresh checkout, use `git clone --branch codex/global-3.58.0 https://github.com/yagoaresarmesto/saveheavenhold.git saveheavenhold-358` and open PowerShell in `saveheavenhold-358`. Playing on Windows also requires OpenSSL and a dedicated MuMu Player 12 Android 12 instance. [Windows launcher guide](windows-launcher-preview.md)

   ```powershell
   py -3.12 -m venv .venv
   .\.venv\Scripts\python.exe -m pip install -e ".[dump-import,panel-art,lobby-notice]"
   .\.venv\Scripts\python.exe -m guardian_tales.launcher.ui --profile "$env:LOCALAPPDATA\SaveHeavenhold-3.58.0"
   ```

3. Choose **Setup → Game files → Select game folder** and select the top-level `Global 3.58.0` folder. In its `APKs` folder, select **both** `base.apk` and `split_config.arm64_v8a.apk` in the same dialog. The launcher recognizes the `Android/data/com.kakaogames.gdts/files` layout. Allow roughly twice the resource size plus room for the APKs and staging.
4. Once the import passes, choose **Select save ZIP** to restore the exported copy. Select a separate, dedicated MuMu instance with either no game installed or the matching 3.58.0 build. Choose **Play** and then **Login as Guest**. Use **Add hero** in the standalone dashboard to look for **ShigotoNeko** on a save that does not already own the hero.

Use the same launcher command and profile path for subsequent sessions. The launcher's **Check for updates** follows published builds from `main`. On Apple Silicon the source launcher also accepts `--profile`. [macOS launcher guide](../experiments/macos-launcher/README.md)

The launcher save ZIP contains the backend's SQLite account. The separate `snapshot import` command still expects the documented 3.57.0 account-snapshot JSON format.

## What changed

The importer reads the build from the dump and checks the package, version name, version code and ARM64 library against the selected APKs. It generates startup tables, summon candidates, gameplay catalogs and download archives from that build. The backend uses the installed content manifest to select the platform response, binary handshake and release filters. The CDN serves the matching versioned URLs and the launcher checks the emulator against the selected profile.

The supplied 3.58.0 tables retain all 2,717 stage IDs and all 5,687 previous item IDs. They add 21 item IDs and four playable forms of ShigotoNeko, including the Myth form. English is the only interface-language table in this dump. French and Spanish would require their matching 3.58.0 resources.

### Updating an existing 3.58 source installation

Stop the play session and close the launcher and dashboards. In the source checkout on `codex/global-3.58.0`, run `git pull --ff-only`. Start the launcher again with the same profile and reopen the game. Existing raw-dump imports can use the corrected summon list and recover the affected gameplay catalogs from their verified startup tables. The corrected list has a new checksum so the client can refresh its cache. This update requires no save edits or bridge reinstall.

For a separate dashboard process, use the same installed `client-data/reference` directory as the backend. A directory containing only loose catalogs lacks the installation manifest and the stock tables required for recovery. If a custom pack reports a missing authored policy, restore the matching file from that pack.

## Verification

| Host check using the supplied 3.58.0 files | Result |
| --- | --- |
| Launcher import | Verified the matching base and ARM64 split, 14,499 resource files and 41 reference files. Prepared 92 download archives and read 1,604 story maps. |
| Resource index | All required paths were available. The report lists 337 missing optional on-demand files and 81 video paths with the alternate encoding available. See `local/client-data/import-report.json` in the profile. |
| Local CDN | Served the versioned Android index, a byte range of the initial archive and a new character asset. A request using the 3.57.0 index URL returned HTTP 404. |
| Backend startup | A loopback client signed in, reconnected and fetched a disposable account. The game API served 129 checksum-verified static table records, the resource URL list and the billing bootstrap. |
| Summon list and draw | Summon entry and event refresh returned the same updated checksum, 123 hero candidates and 133 weapon candidates. The new hero is ShigotoNeko (origin 704). A controlled draw on a five-hero wishlist recruited the hero on fresh and imported test saves. A repeat of the same request kept one hero and one charge. The same generator reproduced all 122 rows of the known-working 3.57 hero list. |
| Hero progression | Starting from the summoned hero, host requests applied level XP, opened an awakening node, evolved 704 → 705 → 706, applied five limit breaks and three blessings, promoted to Myth form 20704 and leveled that form. The fresh save spent XP. The imported save used the configured free-XP policy. Both survived restart and request replay. |
| Guild Raid | The dashboard listed 48 seasons using the 3.58 data. It applied stock season 47 and a custom four-boss lineup with a changed HP-per-bar setting. The map endpoint recognized the supplied season artwork. For season 48, all four boss slots accepted solo practice entry, start, finish, repeat finish and status refresh. This offline mode awards no guild damage or official payouts. |
| Dungeon Kingdom Arena and excavation | A signed-in host test entered scheduled DKA season 37 and listed all seven days of practice season 38. For practice day 1 it sent the selected monster ID to `start-stage` and a test damage value to `end-stage`. The backend accepted the finish and kept practice points at zero. Combat and the APK result screen remain unverified. Excavation listed 92 seasons. Guild check-in, claiming a pickaxe, excavating a rock and refreshing its saved HP all passed without separate mode catalogs. The combined static-data checksum matched the served body. A 3.57 profile retained its selected native DKA season after recovering a missing catalog. |
| Mission Book | Both single claim and Claim All awarded 50 gems at 450 hero evolutions (group 204, step 91) on fresh and imported test saves. A mixed Hero claim also counted actual opened awakening nodes and fully limit-broken Unique heroes. A repeat left balances unchanged. |
| Heavenhold | Princess gifts on both boards delivered one reward and started their six-hour timer. On the original board, the vending machine charged 3,200,000 SP and granted item 9010314. The modern board uses the existing 16-hour regeneration policy, which grants no item. |

The 3.58 summon popup contains the literal labels `sia` and `바다의 만물상` in its prefab. A blank portrait and list beside those labels are consistent with the view failing to populate. The supplied dump contains the Sia and ShigotoNeko illustration bundles. In controlled host draws with the supplied 3.57 and 3.58 tables, Sia (origin 536) could be wishlisted, summoned and leveled on both builds. ShigotoNeko appeared only in the 3.58 pool. Visual recovery on the reporting device remains unverified.

Android observations and the 39-variant campaign coverage documented for 3.57.0 belong to that baseline. For 3.58.0, an in-game check still needs to confirm the initial download, guest sign-in, restored roster, rendering of the new hero, and entering and leaving a stage. [3.57.0 verification history](status.md)

## Prompt for the next version update

> Update this offline backend from [old version] to [new version] on a separate branch. The matching old and new game folders and APK sets are [paths]. Preserve support for the old build and keep player saves, binaries and extracted game data outside Git.
>
> Compare the APK identities, resource indexes and static tables for both builds. Trace the selected build through the launcher, backend, CDN and bridge. Change the bridge only if you find a build-specific dependency. Use the same installed reference directory for the dashboard and game server.
>
> Inspect the replies the client actually receives on entry, refresh and action requests. Compare the old build against its known-working replies and the new build against its tables. Check field names and types, missing versus empty collections, row IDs and order, origin and form IDs, service-specific release dates and versions, and cache checksums. For example, if the release adds a summonable hero, check that Summon entry and refresh both return the hero in the complete candidate list with `VersionFrom` and `SelectableFrom`, and that a client with the old checksum gets the updated list.
>
> Exercise a clean import and a copy of an existing launcher profile. Test missing and outdated generated catalogs. Verify recovery against the matching stock tables, preserve custom catalogs, and check that saved selections still refer to the same content. Look for hard-coded IDs, version checks and separate handlers for fresh and imported saves.
>
> Choose tests from the differences between builds. For each changed table, ID, rule or API response, trace which player actions and dashboards use it. Include features that share the same data or backend code, even when the release notes never mention them. For example, a new hero can also affect upgrade costs and collection milestones.
>
> On disposable fresh and imported saves, use normal game requests to open each affected feature, complete an action and read back the result after reconnecting. Check both the reply the client receives and what the server saves. Replay requests that spend resources or grant rewards and verify they take effect only once. Repeat the affected flows on the previous build and run the full regression suite to catch failures outside the areas you identified.
>
> Identify whether each result came from table inspection, a host request using synthetic inputs, or an observed APK session. For a battle, record who supplied the damage, which mode ran, what score or reward the backend returned, and what persisted. If no emulator is available, mark combat, UI rendering and the result screen as unverified. Run the format checks, document how to update an existing launcher profile, and commit and push the verified changes.
