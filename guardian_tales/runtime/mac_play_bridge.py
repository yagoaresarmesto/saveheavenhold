# SPDX-License-Identifier: Apache-2.0
"""Temporary stock-client routing and certificate trust for rooted MuMu on macOS."""

import re
import time

from guardian_tales.client_versions import DEFAULT_VERSION

from .android_bridge import CERTS, HOSTS, HOSTS_FILE, PACKAGE, Bridge, command
from .mac_bridge import port_pairs

FIREWALL_TABLE = "mangle"
MUMU_SYSTEM_RULE = (
    b"-A OUTPUT -m owner --uid-owner 1000 -m comment --comment "
    b'"NEMU SYSTEM UID RULE" -j ACCEPT\n'
)


class MacMuMuDevice:
    def __init__(self, connection):
        if not connection.serial.startswith("127.0.0.1:"):
            raise ValueError("Select the loopback ADB port of a dedicated MuMu instance")
        self.connection = connection
        self.expected = ("mumu-mac", connection.identity())
        self.adb_path = connection.server[0]
        self.port = int(connection.serial.split(":")[1])

    def check(self):
        if self.connection.identity() != self.expected[1]:
            raise ValueError("The selected ADB transport changed Android devices")
        return self.info()

    def info(self):
        return {"is_android_started": True, "adb_host_ip": "127.0.0.1", "adb_port": self.port}

    def adb(self, *args, check=True):
        if len(args) == 3 and args[0] == "reverse" and args[1].startswith("tcp:"):
            args = ("reverse", "--no-rebind", *args[1:])
        return command(
            [*self.connection.server, "-t", self.connection.transport, *args], check=check
        ).stdout

    def root(self, value):
        if value.startswith(("iptables ", "ip6tables ")):
            program, options = value.split(" ", 1)
            if options.endswith(" -j REJECT"):
                options = options.removesuffix("REJECT") + "DROP"
            output = self.adb("shell", "-T", f"{program} -t {FIREWALL_TABLE} {options}")
            if program == "iptables" and options == "-S OUTPUT":
                # MuMu may repeat its own rule after an ADB reconnect.
                while MUMU_SYSTEM_RULE * 2 in output:
                    output = output.replace(MUMU_SYSTEM_RULE * 2, MUMU_SYSTEM_RULE)
            return output
        return self.adb("shell", "-T", value)

    def root_setting(self):
        return self.root("id -u").strip() == b"0"

    def set_root(self, enabled):
        if self.root_setting() != enabled:
            raise ValueError("Enable Root Access for the selected MuMu instance and restart it")

    def check_prerequisites(self, version=DEFAULT_VERSION):
        if self.connection.inspect(version) != "12":
            raise ValueError("Stock-client play requires a dedicated MuMu Android 12 instance")
        self.set_root(True)
        paths = self.connection.call("shell", "pm", "path", PACKAGE)
        if not any(path.endswith(b"/split_config.arm64_v8a.apk") for path in paths.splitlines()):
            raise ValueError("Install the matching Guardian Tales ARM64 split on this instance")
        wifi = self.connection.call("shell", "cmd", "wifi", "status")
        if not re.search(rb"(?im)^Wi-?Fi is connected\b", wifi):
            raise ValueError("Enable and connect Android Wi-Fi on the selected MuMu instance")
        sockets = self.root("ss -tnp").decode().splitlines()
        if not any(":5555" in line and "10.0.2.2" in line and '"adbd"' in line for line in sockets):
            raise ValueError("The selected MuMu ADB connection does not support session isolation")
        for firewall in ("iptables", "ip6tables"):
            self.root(f"{firewall} -S OUTPUT")


class MacPlayBridge(Bridge):
    def __init__(self, directory, connection, cert_dir, cdn_port, version=DEFAULT_VERSION):
        super().__init__(MacMuMuDevice(connection), directory, cert_dir, cdn_port, version)
        if self.record.get("active") and self.record.get("mac_firewall_table") != FIREWALL_TABLE:
            raise ValueError("The recovery record uses a different Mac firewall table")

    def save(self):
        self.record["mac_firewall_table"] = FIREWALL_TABLE
        super().save()

    def start(self):
        self.device.check_prerequisites(self.version)
        ca = super().start()
        self.check_ready(ca)

    def check_isolation(self):
        chain = self.record["chain"]
        for firewall in ("iptables", "ip6tables"):
            output = self.device.root(f"{firewall} -S OUTPUT").decode().splitlines()
            first = next((line for line in output if line.startswith("-A OUTPUT ")), None)
            if first != f"-A OUTPUT -j {chain}":
                raise ValueError(f"MuMu's {firewall} session isolation is not first in OUTPUT")
            expected = [f"-A {chain} -o lo -j RETURN"]
            if firewall == "iptables":
                expected.append(f"-A {chain} -d 10.0.2.2/32 -p tcp -m tcp --sport 5555 -j RETURN")
            expected.append(f"-A {chain} -j DROP")
            output = self.device.root(f"{firewall} -S {chain}").decode().splitlines()
            if [line for line in output if line.startswith(f"-A {chain} ")] != expected:
                raise ValueError(f"MuMu's {firewall} session isolation changed")

    def check_ready(self, ca):
        self.check_isolation()
        connection = self.device.connection
        mappings = connection.mappings()
        if any(
            mappings.get(f"tcp:{p}") != f"tcp:{t}" for p, t in port_pairs(self.cdn_port).items()
        ):
            raise ValueError("Android is missing a local forwarding port")

        root = self.device.root
        for host in HOSTS[1:]:
            if not root(f"ping -c 1 -W 1 {host}").startswith(f"PING {host} (127.0.0.1)".encode()):
                raise ValueError(f"Android did not resolve {host} to loopback")
        trust = f"{CERTS}/{ca.name}"
        certificate = ca.read_bytes()
        hosts = root(f"cat {HOSTS_FILE}")
        if root(f"cat {trust}") != certificate:
            raise ValueError("Android cannot read the temporary local CA")
        pids = root("pidof zygote64 zygote").split()
        if not pids or any(not pid.isdigit() for pid in pids):
            raise ValueError("Could not identify Android's application launch process")
        for pid in pids:
            namespace = f"/proc/{pid.decode()}/root"
            if root(f"cat {namespace}{trust}") != certificate:
                raise ValueError("Android apps cannot see the temporary local CA")
            if root(f"cat {namespace}{HOSTS_FILE}") != hosts:
                raise ValueError("Android apps cannot see local game routing")

        connection.check_health(self.version)
        response = connection.call(
            "exec-out",
            f"{{ printf 'HEAD /master-global-v{self.version}/Android.index "
            r"HTTP/1.0\r\nHost: localhost\r\n\r\n'; "
            "sleep 2; } | toybox nc -w 5 -W 4 127.0.0.1 18080",
        )
        header, separator, _ = response.partition(b"\r\n\r\n")
        if (
            not separator
            or not re.match(rb"HTTP/1\.[01] 200\b", header)
            or not re.search(rb"(?im)^Content-Length: [1-9][0-9]*\r?$", header)
        ):
            raise ValueError("Android could not read the local resource index")

    def run(self, minutes):
        if self.record.get("active"):
            raise ValueError("Restore the previous Mac play session first")
        try:
            self.start()
            print("MAC PLAY SESSION READY: Android verified local routing and trust.", flush=True)
            deadline = time.monotonic() + minutes * 60
            while time.monotonic() < deadline:
                time.sleep(min(3, max(0, deadline - time.monotonic())))
                self.device.check()
                self.check_isolation()
        except KeyboardInterrupt:
            pass
        finally:
            if self.record.get("active"):
                self.restore()
                print("MAC PLAY SESSION INACTIVE.", flush=True)
