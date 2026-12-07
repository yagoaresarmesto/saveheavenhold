# Apple Silicon launcher preview

The Apple Silicon app includes the backend, content server, Android bridge and Python runtime. It uses the same Setup and Play views as the Windows launcher. Install MuMuPlayer Pro separately and supply your own content pack, save and game APKs.

## First use

1. Download the **SaveHeavenhold-macOS-arm64-preview** artifact from the [macOS launcher preview workflow](https://github.com/yagoaresarmesto/saveheavenhold/actions/workflows/macos-launcher-preview.yml?query=branch%3Aexperiment%2Fmacos-launcher). Extract the artifact and the application ZIP inside it. Open **SaveHeavenhold Preview.app** on an Apple Silicon Mac running macOS 13 or later. This test build uses an ad-hoc signature. [Apple's guidance for opening a trusted app](https://support.apple.com/en-us/102445)
2. In **Setup → Choose Drive folder**, select the directory containing `content-manifest.json`, its original ZIP parts and your `guardian-tales-save-import-*.zip`. Once the game files and account are ready, the launcher opens **Play**. **Server only → Start local session → Open web panel** opens the imported account on the Mac.
3. Under **Play**, click the large destination name. **Create new instance…** creates a fresh Android phone in MuMuPlayer Pro, starts it, waits for Android and asks for the game package. You can also select an existing instance by name and choose **Prepare instance**. Both **Prepare instance** and **Play** can start a stopped instance. The launcher remembers the selected MuMu installation by its bundle across restarts and port changes.
4. Select the European Google Play 3.57.0/431 `.apks` archive, or Command-click the matching base APK and splits together. Check the instance name and confirm. The launcher verifies the installed build. If the supported game is already installed, you can go straight to **Play**.
5. **Play** starts the packaged backend, content server and local ADB bridge. Once Android reads the backend's health response, the launcher opens Guardian Tales. The connection line reports when the game itself completes a protocol handshake with this backend. **Stop session** closes the services and releases the Android port mappings. **Restore MuMu** recovers mappings after an interruption on the same instance.
6. If MuMu omits a running instance, choose **Refresh MuMu**, or use **Developer → Open ADB** in MuMu and **Enter ADB port…** in the launcher. [MuMu developer tools](https://www.mumuplayer.com/help/mac/developer-support-function.html)

## Android game compatibility

In a fresh MuMuPlayer Pro Android 12 instance on Apple Silicon, the standalone launcher installed the EU 3.57.0/431 APK set, opened the Unity activity and reached its own backend from Android with an imported save. During that first launch, the local backend recorded zero new game handshakes. Guest login with the stock APK on a newly prepared Mac instance remains unsupported: the APK uses fixed service addresses, and this Mac bridge provides loopback connectivity for locally configured clients. The Windows lobby result applies to the Windows bridge.

The launcher looks for MuMu in `/Applications` and `~/Applications`. It recognizes MuMuPlayer Pro installations that bundle ADB inside `Contents/MacOS/MuMu Android Device.app/Contents/MacOS/tools/adb`. For an installation elsewhere, select the outer `MuMuPlayer Pro.app` in **Setup → Locate MuMu**.

The preview uses a separate `~/Library/Application Support/SaveHeavenhold Mac Preview/` profile. **Open data folder** in the footer opens the profile and its logs. **Export save ZIP** exports the current account while the session is stopped. For successive previews, download the new artifact and reuse the profile.

## Build and verification

On Apple Silicon, the build runner uses uv, Apple's command line tools and Homebrew. From the repository root, run `bash experiments/macos-launcher/build.sh <new-output-directory>`. The build compiles a standalone OpenSSL 3 CLI from the Homebrew formula's verified source for the launcher's minimum macOS version. The packaged app includes the interpreter, OpenSSL and web panel readers. The workflow extracts the ZIP to a different directory and exercises the packaged UI, native artwork decoder, local server startup and shutdown. Tests with simulated ADB responses are distinct from a physical MuMu lobby test. [Mac bridge scope](../../docs/macos-bridge.md)
