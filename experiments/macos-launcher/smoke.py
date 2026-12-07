# SPDX-License-Identifier: Apache-2.0
"""Run against the extracted .app, outside the checkout, on an arm64 Mac."""

import json
import platform
import sys
import tempfile
import tkinter as tk
from pathlib import Path
from unittest.mock import patch

from UnityPy.export.Texture2DConverter import astc

from guardian_tales.runtime.client_cert import generate, prepare_server_tls


def main():
    app = Path(sys.argv[1]).resolve()
    resources = app / "Contents/Resources"
    assert platform.machine() == "arm64"
    assert Path(sys.executable).resolve().is_relative_to(resources)
    sys.path.insert(0, str(resources))
    from preview import Preview
    from session import default_mumu_app, endpoint, endpoints, mumu_adb

    assert endpoint("16448") == "127.0.0.1:16448"
    with patch(
        "session.subprocess.check_output",
        return_value=(
            "List of devices attached\n127.0.0.1:16448 device\nUSB123 device\nemulator-5554 offline\n"
        ),
    ):
        assert endpoints("adb") == ["127.0.0.1:16448"]
    block = bytes.fromhex("fcfdffffffffffffffff00000000ffff")
    assert astc(block, 4, 4, (4, 4)).getpixel((0, 0)) == (255, 0, 0, 255)
    with tempfile.TemporaryDirectory() as temp:
        folder = Path(temp)
        system_apps = folder / "Applications"
        user_apps = folder / "User" / "Applications"
        (system_apps / "MuMuPlayer.app").mkdir(parents=True)
        mumu = user_apps / "MuMuPlayer Pro.app"
        adb = mumu / "Contents/MacOS/MuMu Android Device.app/Contents/MacOS/tools/adb"
        adb.parent.mkdir(parents=True)
        adb.touch(mode=0o755)
        assert default_mumu_app((system_apps, user_apps)) == mumu
        assert mumu_adb(mumu) == str(adb)
        generate(folder / "cert")
        assert prepare_server_tls(folder / "cert")[1]["server"]
        root = tk.Tk()
        try:
            root.withdraw()
            preview = Preview(root, folder)
            root.update()
            assert not preview.ready()
            # Exercise each worker via the packaged interpreter and a private empty account.
            for path in (preview.session.state, preview.session.content / "reference"):
                path.mkdir(parents=True)
            preview.session.spawn(
                "game",
                [
                    "serve",
                    "--data-dir",
                    preview.session.state,
                    "--reference-dir",
                    preview.session.content / "reference",
                    "--cert-dir",
                    folder / "cert",
                    "--api-port",
                    19100,
                    "--auth-port",
                    19500,
                    "--status-port",
                    19657,
                    "--raid-panel-port",
                    19658,
                ],
            )
            try:
                import time
                from urllib.request import urlopen

                def healthy():
                    try:
                        with urlopen("http://127.0.0.1:19657/health", timeout=1) as response:
                            return json.load(response)["service"] == "Guardian Tales 3.57.0 local"
                    except OSError:
                        return False

                preview.session.wait_for(healthy, time.monotonic() + 30)
            finally:
                preview.session.stop()
            assert not preview.session.workers
        finally:
            root.destroy()
    print("Relocated ARM64 bundle: Tk window, sprite decoding, TLS, game worker and stop passed.")


if __name__ == "__main__":
    main()
