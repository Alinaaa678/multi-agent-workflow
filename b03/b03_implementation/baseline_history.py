"""阶段一设计基线的轻量历史存储；不改动任务状态表。"""

from __future__ import annotations

import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator


class BaselineHistory:
    """按 run_id 保存内容哈希父链；相同内容重复读取不产生新版本。"""

    def __init__(self, db_path: str | Path):
        self.db_path = str(db_path)
        Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self.initialize()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        connection = sqlite3.connect(self.db_path, timeout=10)
        connection.row_factory = sqlite3.Row
        try:
            yield connection
        finally:
            connection.close()

    def initialize(self) -> None:
        with self._connect() as connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS design_baselines (
                    run_id TEXT NOT NULL,
                    revision INTEGER NOT NULL,
                    baseline_id TEXT NOT NULL UNIQUE,
                    sha256 TEXT NOT NULL,
                    parent_baseline_id TEXT,
                    created_at TEXT NOT NULL,
                    PRIMARY KEY (run_id, revision)
                );
                CREATE INDEX IF NOT EXISTS idx_design_baselines_latest
                    ON design_baselines(run_id, revision DESC);
                CREATE TABLE IF NOT EXISTS r1_baselines (
                    run_id TEXT NOT NULL,
                    revision INTEGER NOT NULL,
                    r1_id TEXT NOT NULL,
                    sha256 TEXT NOT NULL,
                    parent_r1_id TEXT,
                    created_at TEXT NOT NULL,
                    PRIMARY KEY (run_id, revision)
                );
                CREATE INDEX IF NOT EXISTS idx_r1_baselines_latest
                    ON r1_baselines(run_id, revision DESC);
                """
            )
            connection.commit()

    def record(self, run_id: str, sha256: str) -> dict:
        """返回当前版本；只有内容变化时才追加 revision。"""
        if len(sha256) != 64 or any(character not in "0123456789abcdef" for character in sha256):
            raise ValueError("baseline sha256 必须是 64 位小写十六进制")
        with self._lock, self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            latest = connection.execute(
                """SELECT revision, baseline_id, sha256, parent_baseline_id
                   FROM design_baselines WHERE run_id = ?
                   ORDER BY revision DESC LIMIT 1""",
                (run_id,),
            ).fetchone()
            if latest is not None and latest["sha256"] == sha256:
                connection.commit()
                return {
                    "revision": latest["revision"],
                    "baseline_id": latest["baseline_id"],
                    "parent_baseline_id": latest["parent_baseline_id"],
                }

            revision = 1 if latest is None else int(latest["revision"]) + 1
            baseline_id = f"BL-{run_id}" if latest is None else f"BL-{run_id}-r{revision}"
            parent_baseline_id = None if latest is None else latest["baseline_id"]
            created_at = datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
            connection.execute(
                """INSERT INTO design_baselines
                   (run_id, revision, baseline_id, sha256, parent_baseline_id, created_at)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (run_id, revision, baseline_id, sha256, parent_baseline_id, created_at),
            )
            connection.commit()
            return {
                "revision": revision,
                "baseline_id": baseline_id,
                "parent_baseline_id": parent_baseline_id,
            }

    def record_r1(self, run_id: str, sha256: str) -> dict:
        """保存 R1 当前内容的版本链；相同内容重复读取不追加版本。"""
        if len(sha256) != 64 or any(character not in "0123456789abcdef" for character in sha256):
            raise ValueError("R1 sha256 必须是 64 位小写十六进制")
        with self._lock, self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            latest = connection.execute(
                """SELECT revision, r1_id, sha256, parent_r1_id
                   FROM r1_baselines WHERE run_id = ?
                   ORDER BY revision DESC LIMIT 1""",
                (run_id,),
            ).fetchone()
            if latest is not None and latest["sha256"] == sha256:
                connection.commit()
                return {
                    "revision": latest["revision"],
                    "r1_id": latest["r1_id"],
                    "parent_r1_id": latest["parent_r1_id"],
                }

            revision = 1 if latest is None else int(latest["revision"]) + 1
            r1_id = f"R1-{sha256[:12]}"
            parent_r1_id = None if latest is None else latest["r1_id"]
            created_at = datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
            connection.execute(
                """INSERT INTO r1_baselines
                   (run_id, revision, r1_id, sha256, parent_r1_id, created_at)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (run_id, revision, r1_id, sha256, parent_r1_id, created_at),
            )
            connection.commit()
            return {"revision": revision, "r1_id": r1_id, "parent_r1_id": parent_r1_id}

    def latest(self, run_id: str) -> dict | None:
        with self._connect() as connection:
            row = connection.execute(
                """SELECT run_id, revision, baseline_id, sha256, parent_baseline_id, created_at
                   FROM design_baselines WHERE run_id = ?
                   ORDER BY revision DESC LIMIT 1""",
                (run_id,),
            ).fetchone()
        return dict(row) if row is not None else None

    def latest_r1(self, run_id: str) -> dict | None:
        with self._connect() as connection:
            row = connection.execute(
                """SELECT run_id, revision, r1_id, sha256, parent_r1_id, created_at
                   FROM r1_baselines WHERE run_id = ?
                   ORDER BY revision DESC LIMIT 1""",
                (run_id,),
            ).fetchone()
        return dict(row) if row is not None else None
