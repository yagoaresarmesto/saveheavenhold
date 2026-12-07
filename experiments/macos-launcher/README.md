# Apple Silicon launcher preview

This experimental build runs the local server and web panel on your Mac and tests a dedicated MuMuPlayer Pro Android instance. The Windows launcher has its own update channel.

## First test

1. Download the **SaveHeavenhold-macOS-arm64-preview** artifact from the successful [macOS launcher preview workflow](https://github.com/yagoaresarmesto/saveheavenhold/actions/workflows/macos-launcher-preview.yml?query=branch%3Aexperiment%2Fmacos-launcher). Sign in to GitHub to download an Actions artifact. Extract the artifact and the application ZIP inside it. Open **SaveHeavenhold Preview.app** on an Apple Silicon Mac running macOS 13 or later. This test build uses an ad-hoc signature and has not been notarized. [Apple's guidance for opening a trusted app](https://support.apple.com/en-us/102445)
2. In **Setup → Choose Drive folder**, select the directory containing `content-manifest.json`, the original content ZIP parts and one `guardian-tales-save-import-*.zip`. **Play → Start server only → Open web panel** tests the imported account without an emulator. Choose **Stop session** when finished.
3. Start a dedicated Android instance in MuMuPlayer Pro and leave it at the Android home screen. In **Play**, use **Refresh MuMu** to list already connected local ADB endpoints. For an instance that is missing, use **Developer → Open ADB** in MuMu and enter its port in the address field. Use **Choose MuMu application** for a nonstandard installation. [MuMu developer tools](https://www.mumuplayer.com/help/mac/developer-support-function.html)
4. Use **Install .apks** for the European Google Play package from Drive. **Check instance** should show the selected address, Android release, ARM64 and Guardian Tales 3.57.0 (431).
5. Choose **Start local MuMu session**. The first hardware milestone is **Android reached the local backend**. The test only forwards localhost ports and checks the backend from Android. A fresh stock game still requires local service-name resolution and certificate trust for lobby access. This preview does not provision these settings or automatically open the game. In an instance already configured for *this* backend, open Guardian Tales and verify guest login, the imported heroes and a second login after a stop/start.
6. Close the game and use **Stop session**. If the emulator disconnected while the session was active, reconnect the same instance and choose **Restore interrupted connection**. Keep the port shown by MuMu along with the exact error text if reporting a problem.

The launcher looks for MuMu in `/Applications` and `~/Applications`. It recognizes MuMuPlayer Pro installations that bundle ADB inside `Contents/MacOS/MuMu Android Device.app/Contents/MacOS/tools/adb`. For an installation elsewhere, select the outer `MuMuPlayer Pro.app` in **Choose MuMu application**.

The preview uses a separate `~/Library/Application Support/SaveHeavenhold Mac Preview/` profile. **Setup → Open data folder** opens the profile and its logs. **Export save ZIP** exports the current account while the session is stopped. For successive previews, download the new artifact and reuse the profile.

## Build and verification

On Apple Silicon, the build runner uses uv, Apple's command line tools and Homebrew. From the repository root, run `bash experiments/macos-launcher/build.sh <new-output-directory>`. The build compiles a standalone OpenSSL 3 CLI from the Homebrew formula's verified source for the launcher's minimum macOS version. The packaged app includes the interpreter, OpenSSL and web panel readers. The workflow extracts the ZIP to a different directory and exercises the packaged UI, native artwork decoder, local server startup and shutdown. Tests with simulated ADB responses are distinct from a physical MuMu lobby test. [Mac bridge scope](../../docs/macos-bridge.md)
