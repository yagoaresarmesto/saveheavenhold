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

## Verification

| Host check using the supplied 3.58.0 files | Result |
| --- | --- |
| Launcher import | Verified the matching base and ARM64 split, 14,499 resource files and 41 reference files. Prepared 92 download archives and read 1,604 story maps. |
| Resource index | All required paths were available. The report lists 337 missing optional on-demand files and 81 video paths with the alternate encoding available. See `local/client-data/import-report.json` in the profile. |
| Local CDN | Served the versioned Android index, a byte range of the initial archive and a new character asset. A request using the 3.57.0 index URL returned HTTP 404. |
| Backend startup | A loopback client signed in, reconnected and fetched a disposable account. The game API served 129 checksum-verified static table records, the resource URL list and the billing bootstrap. |
| New hero | The summon wishlist accepted ShigotoNeko. The dashboard recruited the hero on the disposable account, and the backend returned the hero when the account reconnected after a restart. |

Android observations and the 39-variant campaign coverage documented for 3.57.0 belong to that baseline. For 3.58.0, an in-game check still needs to confirm the initial download, guest sign-in, restored roster, rendering of the new hero, and entering and leaving a stage. [3.57.0 verification history](status.md)
