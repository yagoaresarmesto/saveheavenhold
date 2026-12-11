# Windows launcher

Extract the complete Windows x64 ZIP into a writable folder and double-click **Launcher.exe**. Python, OpenSSL and the dashboard readers are included. Keep the emulator installation and your downloaded game files separate. The launcher stores your profile in **Player data**, next to **Application**.

**First use with your own files.** In **Setup → Game files → Select game folder**, choose your raw device dump. Then select **base.apk and all its matching splits together**, or one complete `.apks` archive. The launcher recognizes `game/com.kakaogames.gdts/files`, `Android/data/com.kakaogames.gdts/files`, and the `files` directory itself. Use the ARM64 Google Play files for **Global 3.57.0 (431)** or **Global 3.58.0 (433)**. The base APK, splits and resource version must all match.

The launcher copies public game resources, reads the supplied APK metadata without executing it, reconstructs startup tables and gameplay catalogs, and builds the initial and on-demand download archives. It verifies indexed resource hashes and the installed output. Neither a content pack nor an Internet download is needed for this route. Keep roughly twice the dump's resource size free, plus APKs and working space. The selected files remain unchanged; account credentials, preferences and databases are excluded from the resource server.

Next choose **Local account → Select save ZIP**. Account import checks the checksum and SQLite integrity. The launcher keeps verified copies of the APKs you selected during dump import. Select a running dedicated MuMu instance and click **Play**. An empty instance receives the game automatically. If the matching build is already installed, the launcher starts the session directly.

Missing on-demand resources are listed in `Player data/local/client-data/import-report.json` and counted in Setup. Available alternate video codecs are recorded separately. Missing downloads cannot be reconstructed: download the wanted content in the matching game before dumping it. This route retains the backend's existing offline policies, including free upgrades and configured summon weights; APK billing identifiers absent from the client produce an empty billing catalog. It does not add unsupported server gameplay.

**Using a prepared pack.** **Select manifest** and **Choose Drive folder** remain available. Unpack a Drive wrapper ZIP first, keep the manifest next to its original ZIP parts, and leave the save ZIP intact. Once both content and an account are ready, the launcher switches to **Play** and opens there on subsequent starts.

**Update the game on your existing instance.** Stop the local session and open **Setup → Game files → Change game files**. Choose **Game folder and APKs** for a fresh device dump or **Prepared content manifest** for a pack. Once the files are verified, select your usual running MuMu instance and click **Play**. If the instance has Global 3.57.0 and your dump is Global 3.58.0, confirm the update. The launcher installs the APKs from the dump in place, keeps the Android app data and continues into the game. Your launcher save carries over. To play an older version, select a separate dedicated instance for that version.

If the replacement uses different static game data, the launcher keeps the previous mode settings under `Player data/local/client-data/mode-settings-backups` and restores them when you switch back to matching data.

Before extraction, the launcher checks the ZIP parts, available disk space and Windows path lengths. It also tries creating and renaming a folder inside **Player data/local**. The progress bar shows the count for the current phase, including resource verification. If Windows blocks the final folder move, close anything using that folder and select **Setup → Retry installation**. You can close and reopen the launcher first. It keeps the verified pack and resumes the final move. If you also selected a save ZIP, keep it available until the account import finishes.

**Try the dashboard.** Select **Server only**, start the local session, then open the web panel. This profile uses separate host ports and can run alongside the regular installation. Close the launcher or choose **Stop session** to stop its services. Each service writes its log under **Player data/logs**.

In **Setup**, the **Game files** row shows the current phase, resource count and any installation retry. When the importer checks the save, progress moves to **Local account**. In **Play**, click the large destination name to switch instances. The primary button changes from **Play** to **Open web panel** once the session is running. Session messages appear below the destination. The footer shows the installed version, update check and data folder.

Use the **Play** and **Setup** controls in the header to switch views. The highlighted control marks the current view. Keyboard users can move focus with **Tab** and activate a focused button with **Space**.

**Play on Windows.** Start a dedicated non-main MuMu Player 12 Android 12 instance and leave it at the Android home screen. Select it from the list. To install or update the game separately, choose **Install / update APKs**. If the profile has no retained APKs, select the matching European Google Play `.apks` archive or select the base APK and all its splits together. Choose **Play** to start the local services and open Guardian Tales on that instance. The game session needs the usual game ports free. The [MuMu bridge](mumu-client.md) temporarily configures the selected instance and restores it on stop.

On startup and when you choose **Refresh MuMu**, the launcher looks for `mumu-cli.exe` or `MuMuManager.exe` in the `nx_main` and `shell` folders of standard MuMu installations under `%ProgramFiles%/Netease`. For a custom installation, use **Setup → Locate MuMu** to select either executable. The saved path takes priority.

**If Play fails.** The launcher shows which step failed and an action beside the message. Start an offline instance in MuMu, then choose **Refresh MuMu**. For a service failure, **Open log** opens that service's log. Use **Restore MuMu** if an interrupted session needs recovery. If only the Android app failed to open, **Retry opening game** uses the running session.

**Return to a source checkout.** Stop the launcher and open the usual checkout. Keep **Player data** to use the same portable profile later.

**Back up your progress.** Stop the session, open **Setup → Local account → Export save ZIP** and choose a location outside the launcher folder. The ZIP contains the current account database and its checksum. The launcher checks the backup by restoring it in a temporary folder before reporting success. You can keep the ZIP on another drive or upload it to your own Drive. To restore it, open **Setup → Select save ZIP** in a fresh launcher profile. Import the game content separately. **Choose Drive folder** also recognizes the default `guardian-tales-save-import-…zip` filename.

**Update the portable launcher.** Stop your local session, choose **Check for updates** at the bottom of the window and confirm the download. The launcher checks the published size and SHA-256 from GitHub, tests the new runtime and restarts into it. Continue to open the original **Launcher.exe**. The account, resources, certificates and selected instance stay in the same **Player data** folder. An interrupted download can be retried from the same button.

## Updating an older installation

If your launcher predates the repository rename (build 14 or earlier), download the [latest Windows ZIP](https://github.com/yagoaresarmesto/saveheavenhold/releases/latest/download/Guardian-Tales-Launcher-Windows-x64.zip) once and extract it to a new folder. Stop your session and close the old launcher. Copy its **Player data** folder next to the new **Launcher.exe**, then open it. Your account, resources and emulator selection will be there. From build 15 onward, **Check for updates** uses the permanent GitHub repository ID.

The same manual update steps also work if an older launcher reports `CERTIFICATE_VERIFY_FAILED`. The current launcher uses the system trust store and the public certificate authorities bundled with certifi for GitHub checks and downloads.

**Launcher icon on older installations.** Checking for updates also updates the window icon. If the original **Launcher.exe** still shows the old icon in File Explorer, close the launcher and copy just **Launcher.exe** from the new ZIP over the original file.

## Verification

On December 8, 2026, a Global 3.58.0 (433) device dump and its base and ARM64 split APKs completed a host-side import. The launcher verified 14,499 resources and 41 reference files and built 1,604 story-map catalogs. This dump lacked 337 optional downloads. The player reached the game on 3.58. Host checks verified the local summon menu and both ShigotoNeko collaboration movies. Display of the updated banners in MuMu still needs an in-game check.

To load the collaboration after a backend update, click **Stop** in the launcher, then **Play**, and open **Summon** in the game. The existing 3.58 installation and save can be used directly.

On December 7, 2026, the raw Global 3.57 dump plus its base/ARM64 APK set completed a host-side import into an isolated profile: 14,852 resource files, 41 references and 1,622 story-map catalogs. The dump omitted 359 on-demand files (mostly optional Japanese/Korean voices and dialogue, plus three content groups); 79 missing video entries had a preserved alternate codec. Hash verification, generated catalog readers, transactional installation, save preservation and automatic APK-install dispatch are checked separately from gameplay. A fresh MuMu/APK playthrough of this import route remains unverified.

On December 3, 2026, a tester imported the Drive pack and account into an empty launcher profile on an existing Windows installation. The launcher verified 15,941 resources and 43 references. In a new MuMu instance, the tester reached the lobby with the expected heroes and completed **Download All**.

After closing the game, launcher and emulator, the tester reopened the same instance and launcher. The instance was still selected, and the game returned to the lobby with the expected heroes. The account import and resource download were each needed only once.

The one-click launch was also checked in a running dedicated MuMu instance using a temporary profile. Android reported Guardian Tales as the foreground activity after the local session became ready. An offline instance was checked separately in the launcher UI.

## Building and publishing

Use Windows x64 CPython 3.11+ with Tcl/Tk, Git for Windows with its x64 OpenSSL executable and matching DLLs, the .NET Framework C# compiler and the Visual Studio C++ x64 build tools. The packager locates Microsoft's x64 redistributable CRT with `vswhere`. For a custom build environment, pass its `x64/Microsoft.VC*.CRT` directory with `--vc-crt-dir`. The launcher includes the C++ DLLs used for web panel textures beside its Python executable.

In the build environment install the project's `panel-art`, `static-data`, `lobby-notice`, `hero-trials` and `dump-import` extras, plus `packaging` and `certifi`. Run `python scripts/build_windows_launcher.py <new-output-folder>`. The output is a portable directory and a ZIP beside it. For a source launcher, install `.[dump-import]` before running `python -m guardian_tales.launcher.ui`.

To publish a Windows update, open the [Windows launcher workflow](https://github.com/yagoaresarmesto/saveheavenhold/actions/workflows/windows-launcher.yml), select **Run workflow**, choose **main** and enter a new version such as `1.1` or `1.0.1`. The workflow packages the launcher and backend at that commit, checks the Windows runtime and publishes the ZIP to [Releases](https://github.com/yagoaresarmesto/saveheavenhold/releases). This also delivers changes confined to the backend or web panel. Ordinary pushes run the project tests. Pull requests affecting the launcher or its packaging also build a test ZIP.

For a correction that keeps the current public version, enter that exact version and select **Publish a new build of the same public version**. The higher internal build number lets existing installations receive the correction through **Check for updates**.
