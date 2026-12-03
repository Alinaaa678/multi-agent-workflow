from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from backend.store import BlackboardStore  # noqa: E402


class BlackboardStoreTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(dir=ROOT)
        self.store = BlackboardStore(Path(self.temporary.name) / "data")

    def tearDown(self):
        self.temporary.cleanup()

    def test_windows_transient_replace_lock_is_retried(self):
        real_replace = os.replace
        attempts = 0

        def replace_with_transient_lock(source, target):
            nonlocal attempts
            attempts += 1
            if attempts < 3:
                raise PermissionError("transient Windows file lock")
            return real_replace(source, target)

        with patch("backend.store.os.replace", side_effect=replace_with_transient_lock):
            self.store.save({"run_id": "RUN-RETRY1", "value": "已保存"})
        self.assertEqual(3, attempts)
        self.assertEqual("已保存", self.store.get("RUN-RETRY1")["value"])

    def test_persistent_replace_lock_is_not_reported_as_saved(self):
        with patch("backend.store.os.replace", side_effect=PermissionError("persistent lock")):
            with self.assertRaises(PermissionError):
                self.store.save({"run_id": "RUN-LOCKED1", "value": "未保存"})
        self.assertFalse((Path(self.temporary.name) / "data" / "RUN-LOCKED1.json").exists())


if __name__ == "__main__":
    unittest.main()
