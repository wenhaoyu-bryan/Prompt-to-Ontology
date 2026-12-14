"""Hash and persist immutable input snapshots for local packages."""

from contextlib import closing, contextmanager
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
import sqlite3
from typing import Iterator


@dataclass(frozen=True)
class SnapshotRecord:
    snapshot_id: str
    mapping_version: str
    payload: str

    @classmethod
    def build(cls, mapping_version: str, payload: str) -> "SnapshotRecord":
        digest = sha256(f"{mapping_version}\0{payload}".encode("utf-8")).hexdigest()
        return cls(digest, mapping_version, payload)


class SnapshotStore:
    def __init__(self, path: Path):
        self.path = path

    @staticmethod
    def _schema_exists(connection: sqlite3.Connection) -> bool:
        version = connection.execute("PRAGMA user_version").fetchone()[0]
        if version not in (0, 1):
            raise ValueError(f"Unsupported SQLite snapshot schema: {version}")
        return version == 1

    @contextmanager
    def writer(self) -> Iterator[sqlite3.Connection]:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.path)) as connection, connection:
            connection.execute("PRAGMA foreign_keys = ON")
            connection.execute("BEGIN IMMEDIATE")
            if not self._schema_exists(connection):
                connection.execute(
                    """CREATE TABLE snapshots (
                        snapshot_id TEXT PRIMARY KEY NOT NULL,
                        mapping_version TEXT NOT NULL,
                        payload TEXT NOT NULL
                    )"""
                )
                connection.execute(
                    """CREATE TABLE active_snapshot (
                        slot INTEGER PRIMARY KEY CHECK (slot = 1),
                        snapshot_id TEXT NOT NULL REFERENCES snapshots (snapshot_id)
                    )"""
                )
                connection.execute("PRAGMA user_version = 1")
            yield connection

    @classmethod
    def read_record(cls, connection: sqlite3.Connection, snapshot_id: str | None = None) -> SnapshotRecord | None:
        if not cls._schema_exists(connection):
            return None
        if snapshot_id is None:
            row = connection.execute(
                """SELECT active.snapshot_id, snapshots.mapping_version, snapshots.payload
                FROM active_snapshot AS active
                LEFT JOIN snapshots ON snapshots.snapshot_id = active.snapshot_id
                WHERE active.slot = 1"""
            ).fetchone()
        else:
            row = connection.execute(
                "SELECT snapshot_id, mapping_version, payload FROM snapshots WHERE snapshot_id = ?",
                (snapshot_id,),
            ).fetchone()
        if row is None:
            return None
        found_id, mapping_version, payload = row
        if not isinstance(mapping_version, str) or not isinstance(payload, str):
            raise ValueError("Invalid input snapshot record")
        snapshot = SnapshotRecord.build(mapping_version, payload)
        if snapshot.snapshot_id != found_id:
            raise ValueError("Input snapshot content does not match its ID")
        return snapshot

    @classmethod
    def save_record(cls, connection: sqlite3.Connection, snapshot: SnapshotRecord) -> None:
        connection.execute(
            """INSERT INTO snapshots (snapshot_id, mapping_version, payload) VALUES (?, ?, ?)
            ON CONFLICT (snapshot_id) DO NOTHING""",
            (snapshot.snapshot_id, snapshot.mapping_version, snapshot.payload),
        )
        if cls.read_record(connection, snapshot.snapshot_id) != snapshot:
            raise ValueError("Input snapshot conflicts with stored content")
