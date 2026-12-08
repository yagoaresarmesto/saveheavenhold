# Guardian Tales - Local Launcher for macOS

The Apple Silicon app includes the backend, content server, Android bridge and Python runtime. It uses the same Setup and Play views as the Windows launcher. Install MuMuPlayer Pro separately and supply your own raw game dump or prepared content pack, local save and matching game APKs.

## First use

1. Download and extract the latest **macOS launcher 1.1** ZIP from [Releases](https://github.com/yagoaresarmesto/saveheavenhold/releases). Open **Guardian Tales - Local Launcher.app** on an Apple Silicon Mac running macOS 13 or later. The app uses an ad-hoc signature. [Apple's guidance for opening a trusted app](https://support.apple.com/en-us/102445)
2. In **Setup → Select game folder**, choose your raw Global 3.57.0 dump and select **base.apk and its ARM64 split together** with Command-click, or choose one complete `.apks` archive. The launcher prepares the startup tables, gameplay catalogs and offline download archives, retains verified APK copies, and reports missing optional content. Import your local account with **Select save ZIP**. Alternatively, **Choose Drive folder** imports the prepared manifest, original ZIP parts and account ZIP; extract only outer `drive-download-*.zip` wrappers first. Once the game files and account are ready, the launcher opens **Play**. **Server only → Start local session → Open web panel** opens the imported account on the Mac.
3. Under **Play**, click the large destination name. **Create new instance…** creates a dedicated MuMu phone with Root Access enabled and a read-only system disk, starts it, waits for Android and asks for the game package. For an existing dedicated instance, use Android 12, enable **Root Access**, choose **Readonly** for **System Disk Mode**, and restart the instance if you changed its settings. Android Wi-Fi must be connected. Both **Prepare instance** and **Play** can start a stopped instance. They also start MuMu’s local ADB server on port 5037 when needed and reuse it when it is already running. The launcher remembers the selected instance by its MuMu bundle and looks up its current ADB port when connecting, including during Android startup.
4. With a dump import, **Play** and **Prepare instance** use the retained APKs automatically if the game is absent. With a prepared pack, select the European Google Play 3.57.0/431 `.apks` archive, or Command-click the matching base APK and splits together, check the instance name and confirm. The launcher verifies the installed build. If the supported game is already installed, you can go straight to **Play**.
5. **Play** starts the packaged backend and content server and verifies that the backend loaded the imported account. The bridge temporarily directs the game service names to Android loopback, installs the launcher profile's public CA in Android's trust store, and isolates the instance from external traffic. It verifies routing, trust, and the resource index before opening Guardian Tales. Tap the game's title screen to continue and choose **Login as Guest** if prompted. The connection line uses fresh backend events to report configuration, sign-in, account retrieval and village entry. **Stop session** closes the game, restores Android's original routing and trust, and stops the local services. After an interrupted session, use **Restore MuMu** on the same instance.
6. If MuMu omits a running instance, choose **Refresh MuMu**, or use **Developer → Open ADB** in MuMu and **Enter ADB port…** in the launcher. [MuMu developer tools](https://www.mumuplayer.com/help/mac/developer-support-function.html)

## Updating the macOS launcher

Open the app in a writable folder such as `~/Applications`. Stop any running session, click **Check for updates** in the footer and confirm the download. The launcher checks the published package and reopens the updated app. The public version and internal build number identify the release. Version 1.0 build 6 and later can update to 1.1 this way. The save, imported resources and MuMu settings use the same Application Support profile after the update.

The original 1.0 (build 3) needs one manual update. Quit the old app and replace it with the newer app from the macOS release. Subsequent updates are available from the footer.

## Android game compatibility

The source launcher on this branch also accepts Global 3.58.0 (433) with its matching raw dump and APKs. To try it from the repository root with a separate profile, run `python experiments/macos-launcher/preview.py --profile "$HOME/Library/Application Support/SaveHeavenhold-3.58.0"`. The packaged releases and Android observations below target 3.57.0. [3.58.0 setup and verification](../../docs/global-3.58.md)

Play requires the Google Play EU 3.57.0/431 base APK and ARM64 split. The server-only mode runs without MuMu.

On Apple Silicon, **Play** in the relocated app generated certificates, verified Android trust, and opened the stock client on an existing MuMuPlayer Pro Android 12 instance. With a separate copy of an imported save, the backend recorded a fresh game sign-in, account fetch, and local village entry. **Stop session** restored the original Android hosts and ADB mappings and stopped the workers.

The launcher looks for MuMu in `/Applications` and `~/Applications`. It recognizes MuMuPlayer Pro installations that bundle ADB inside `Contents/MacOS/MuMu Android Device.app/Contents/MacOS/tools/adb`. For an installation elsewhere, select the outer `MuMuPlayer Pro.app` in **Setup → Locate MuMu**.

Version 1.1 reuses the existing `~/Library/Application Support/SaveHeavenhold Mac Preview/` profile from 0.7 and 1.0. **Open data folder** in the footer opens the profile and its logs. **Export save ZIP** exports the current account while the session is stopped. Updating the app preserves the imported account, game files and MuMu selection. The new dump import and retained-APK flow have automated host/UI checks; a new MuMu playthrough of version 1.1 is separate from the version 1.0 observation above.

## Build and verification

Every push to `main` builds an Apple Silicon artifact from that commit, including its backend. Pull requests that change launcher or runtime code also build and test the package. To publish, wait for the **macOS launcher** push build for the current `main` commit to succeed. Select **Actions → macOS launcher → Run workflow**, choose **main** and enable **Publish the ZIP already tested on main**. Publication runs on Ubuntu, downloads the tested artifact for that exact commit, and checks its bundled version and build number. The release tag `launcher-mac-<build number>` uses the original macOS build number so installed launchers can recognize the update.

If the Mac build failed or its artifact expired, rerun the original push build before publishing. A publication retry with the same ZIP recognizes the existing release.

On Apple Silicon, the build runner uses uv, Apple's command line tools and Homebrew. From the repository root, run `bash experiments/macos-launcher/build.sh <new-output-directory>`. The build compiles a standalone OpenSSL 3 CLI from the Homebrew formula's verified source for the launcher's minimum macOS version. The packaged app includes the interpreter, OpenSSL and web panel readers. The workflow extracts the ZIP to a different directory and exercises the packaged UI, native artwork decoder, local server startup and shutdown. Tests with simulated ADB responses are distinct from a physical MuMu lobby test. [Mac bridge scope](../../docs/macos-bridge.md)
