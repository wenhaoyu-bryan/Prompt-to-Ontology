"""Retail-only lookup index, review metadata and legacy active pointer."""

from contextlib import closing
import sqlite3
from typing import Callable

from p2o.storage import SnapshotRecord, SnapshotStore as BaseSnapshotStore

from . import lookup


class SnapshotStore(BaseSnapshotStore):
    @staticmethod
    def _require_runtime_store(connection: sqlite3.Connection) -> None:
        if connection.execute("SELECT 1 FROM sqlite_master WHERE name='p2o_workspace'").fetchone():
            raise ValueError("Use --workspace for installed packages")

    @classmethod
    def save_record(cls, connection: sqlite3.Connection, snapshot: SnapshotRecord) -> None:
        super().save_record(connection, snapshot)
        lookup.rebuild(connection, snapshot.snapshot_id, snapshot.payload)

    @classmethod
    def _activate(cls, connection: sqlite3.Connection, snapshot: SnapshotRecord, review: str | None = None) -> None:
        cls._require_runtime_store(connection)
        cls.save_record(connection, snapshot)
        # Optional review material can change independently of the immutable inputs.
        # This additive table leaves existing v1 databases readable without a write.
        connection.execute(
            """CREATE TABLE IF NOT EXISTS snapshot_reviews (
                snapshot_id TEXT PRIMARY KEY NOT NULL REFERENCES snapshots(snapshot_id),
                material TEXT NOT NULL
            )"""
        )
        if review is None:
            connection.execute("DELETE FROM snapshot_reviews WHERE snapshot_id = ?", (snapshot.snapshot_id,))
        else:
            connection.execute(
                """INSERT INTO snapshot_reviews (snapshot_id, material) VALUES (?, ?)
                ON CONFLICT (snapshot_id) DO UPDATE SET material = excluded.material""",
                (snapshot.snapshot_id, review),
            )
        connection.execute(
            """INSERT INTO active_snapshot (slot, snapshot_id) VALUES (1, ?)
            ON CONFLICT (slot) DO UPDATE SET snapshot_id = excluded.snapshot_id
            WHERE active_snapshot.snapshot_id != excluded.snapshot_id""",
            (snapshot.snapshot_id,),
        )

    def read(self, snapshot_id: str | None = None) -> SnapshotRecord | None:
        try:
            self.path.stat()
        except FileNotFoundError:
            return None
        uri = f"{self.path.resolve().as_uri()}?mode=ro"
        with closing(sqlite3.connect(uri, uri=True)) as connection:
            self._require_runtime_store(connection)
            return self.read_record(connection, snapshot_id)

    def decision_inputs(
        self, record: SnapshotRecord, line_ids: tuple[str, ...], *, connection: sqlite3.Connection | None = None,
    ):
        if not line_ids or len(line_ids) > lookup.MAX_LINES or len(record.payload) < lookup.MIN_CHARS:
            return None
        if connection is not None:
            return lookup.select(connection, record.snapshot_id, record.payload, line_ids)
        uri = f"{self.path.resolve().as_uri()}?mode=ro"
        with closing(sqlite3.connect(uri, uri=True)) as connection:
            return lookup.select(connection, record.snapshot_id, record.payload, line_ids)

    def read_review(self, snapshot_id: str) -> str | None:
        try:
            self.path.stat()
        except FileNotFoundError:
            return None
        uri = f"{self.path.resolve().as_uri()}?mode=ro"
        with closing(sqlite3.connect(uri, uri=True)) as connection:
            if not connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'snapshot_reviews'"
            ).fetchone():
                return None
            row = connection.execute(
                "SELECT material FROM snapshot_reviews WHERE snapshot_id = ?", (snapshot_id,)
            ).fetchone()
            return row[0] if row else None

    def load_active(self, initial: Callable[[], tuple[SnapshotRecord, str | None]]) -> SnapshotRecord:
        snapshot = self.read()
        if snapshot is not None:
            return snapshot
        with self.writer() as connection:
            snapshot = self.read_record(connection)
            if snapshot is None:
                snapshot, review = initial()
                self._activate(connection, snapshot, review)
            return snapshot

    def activate(
        self, snapshot: SnapshotRecord, read_legacy: Callable[[], SnapshotRecord | None], *, review: str | None = None,
    ) -> None:
        with self.writer() as connection:
            if self.read_record(connection) is None:
                legacy = read_legacy()
                if legacy is not None:
                    self._activate(connection, legacy)
            self._activate(connection, snapshot, review)
