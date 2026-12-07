# Test a Mac emulator against the local backend

Use this procedure on an Apple Silicon Mac with a dedicated ARM64 Android instance. The Mac adapter checks the installed 3.57.0/431 build and forwards Android loopback ports to the local services. For the stock game on MuMu, use **Play** in the [Mac launcher](../experiments/macos-launcher/README.md) or the `play` command below. These also set up temporary local hostname routing and certificate trust.

## Select the instance

1. In MuMuPlayer Pro, start your test instance. Use **Developer → Open ADB** or **Tools → Open ADB** to find its ADB port. Return to the Mac terminal for the commands below. [MuMu developer tools](https://www.mumuplayer.com/help/mac/developer-support-function.html) · [MuMu ADB menu](https://www.mumuplayer.com/help/mac/connect-adb.html)
2. If using BlueStacks Air instead, select a dedicated instance with ADB enabled if the installed version offers it. Use the local endpoint shown by that version or the device serial listed by your Mac ADB. Support depends on the instance exposing ADB with reverse forwarding and Android's Toybox netcat. [BlueStacks Air support](https://support.bluestacks.com/hc/en-us/categories/32272865984397-BlueStacks-Air-for-Mac)
3. From the repository root, enter the device serial when prompted. For a port shown by MuMu, enter `127.0.0.1:` followed by that port. An existing local `emulator-N` serial from `adb devices -l` is also accepted. The CLI searches PATH, the Android SDK and MuMu's bundled ADB. If needed, append `--adb "/actual/path/to/adb"` to each command. [Google SDK Platform-Tools](https://developer.android.com/tools/releases/platform-tools)

```zsh
read "GT_SERIAL?Dedicated instance ADB serial: "
./.venv/bin/python -m guardian_tales android-bridge mac check --serial "$GT_SERIAL"
```

Expect **ADB CHECK PASSED** with the Android release and game version. You can run this before starting the host services. If the device is offline or unauthorized, check the emulator's ADB settings and serial.

## Test the connection

Start the backend with your restored state and `local/client-tls`. Start the CDN on host port 18081. Use the same Mac terminal and device serial as above:

```zsh
./.venv/bin/python -m guardian_tales android-bridge mac run --serial "$GT_SERIAL" --cert-dir local/client-tls --cdn-port 18081 --minutes 0.5
```

Expect **LOCAL PORTS READY** after a TLS and CDN check on the host and an HTTP health check from Android. After 30 seconds, expect **LOCAL PORTS INACTIVE**. While active, clients configured for localhost can reach ports 10100, 10500 and 17657 at the same host ports, and port 18080 at the chosen host CDN port. The command requires ordinary ADB access. Android root settings, system trust, DNS and firewall settings stay as configured by the user. The emulator retains its normal network access.

To end a longer session, press **Ctrl+C** before closing the emulator. If the device disconnects or the controller is killed, restart the same instance with the same serial and run:

```zsh
./.venv/bin/python -m guardian_tales android-bridge mac restore --serial "$GT_SERIAL"
```

The recovery record is stored in `local/mac-android-bridge/mac-forward.json`. Use the same session directory if you supplied `--session-dir`. Existing mappings are preserved. Cleanup checks the device identity and each target before removing a mapping.

On an M4 Pro with MuMuPlayer Pro, **Start local MuMu session** reached **LOCAL PORTS READY** using an isolated account. **Stop session** restored the original port mappings. Both Android's curl and the Toybox netcat fallback verified a loopback test server on that instance. Automated tests also exercise failed health checks and cleanup with simulated ADB responses. BlueStacks Air compatibility remains unverified.

## Play on a dedicated MuMu instance

Enable Root Access in a dedicated MuMu Android 12 instance with a read-only system disk, connect Android Wi-Fi, and use the matching base APK and ARM64 split. Start the backend with the imported save and the resource server as above. With the game closed, run:

```zsh
./.venv/bin/python -m guardian_tales android-bridge mac play --serial "$GT_SERIAL" --minutes 30
```

Wait for **MAC PLAY SESSION READY** before opening the game. Tap the title screen to continue and choose **Login as Guest** if prompted. The bridge temporarily installs the local public CA and game hostname mappings in the selected instance and blocks its external traffic. The readiness check confirms the Android app launch processes can see the temporary trust and routes. Close the game and press **Ctrl+C** to restore the instance. Use the `restore` command above with the current endpoint of the same instance after an interrupted `play` session. The recovery record for `play` is `session.json` in the session directory.
