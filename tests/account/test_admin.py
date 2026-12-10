# SPDX-License-Identifier: Apache-2.0
"""The backend retains exclusive ownership of its state directory."""

import asyncio
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from guardian_tales.runtime.bootstrap import GuestStore
from guardian_tales.runtime.server import LocalServer
from guardian_tales.runtime.state_lock import StateLock


class BackendStateLockTests(unittest.TestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.database = self.directory / "server.sqlite3"

    def test_running_backend_blocks_a_second_owner_until_closed(self):
        server = LocalServer(self.directory, 0, 0, 0)
        try:
            with self.assertRaisesRegex(RuntimeError, "in use"):
                LocalServer(self.directory, 0, 0, 0)
        finally:
            asyncio.run(server.close())
        with StateLock(self.directory):
            pass

    def test_constructor_and_startup_failures_release_the_state_lock(self):
        with closing(sqlite3.connect(self.database)) as db, db:
            GuestStore(db)
            db.execute("UPDATE local_account SET schema_version=999")
        with self.assertRaises(ValueError):
            LocalServer(self.directory, 0, 0, 0)
        with StateLock(self.directory):
            pass
        with closing(sqlite3.connect(self.database)) as db, db:
            db.execute("UPDATE local_account SET schema_version=3")
        server = LocalServer(self.directory, 0, 0, 0, cert_dir=self.directory / "missing-tls")
        with self.assertRaises(FileNotFoundError):
            asyncio.run(server.start())
        with StateLock(self.directory):
            pass
