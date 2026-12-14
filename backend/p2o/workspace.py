"""Local package revisions. Each workspace has its own SQLite file and active pointer."""

from contextlib import closing, contextmanager
from dataclasses import dataclass
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import sqlite3
from tempfile import TemporaryDirectory

from .execution import SnapshotRequestError, SnapshotUnavailableError


class WorkspaceError(ValueError):
    pass


@dataclass(frozen=True)
class Revision:
    snapshot_id: str
    metadata: str

    @property
    def id(self):
        return sha256(f"{self.snapshot_id}\0{self.metadata}".encode()).hexdigest()


class Workspace:
    def __init__(self, name: str):
        if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,62}", name):
            raise SnapshotRequestError("Use a lowercase workspace name, up to 63 letters, digits, _ or -")
        self.name = name
        home = os.environ.get("P2O_HOME")
        if home is not None and not Path(home).is_absolute():
            raise SnapshotRequestError("P2O_HOME must be an absolute directory")
        self.directory = (Path(home) if home else Path.home() / ".p2o") / "workspaces"
        self.path = self.directory / f"{name}.sqlite3"
        if self.directory.is_symlink() or self.path.is_symlink():
            raise WorkspaceError("Workspace paths must not be symbolic links")
        if self.path.exists() and (not self.path.is_file() or self.path.stat().st_nlink != 1):
            raise WorkspaceError("Workspace must use its own database file")

    @contextmanager
    def destination(self, install: bool):
        if not install:
            yield self.path
            return
        # Publish only a fully committed file. A competing install cannot overwrite it.
        self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        with TemporaryDirectory(dir=self.directory) as tmp:
            staged = Path(tmp) / "package.sqlite3"
            yield staged
            staged.chmod(0o600)
            try:
                os.link(staged, self.path)
            except FileExistsError:
                raise WorkspaceError("Workspace already exists. Use package replace") from None

    @contextmanager
    def reader(self):
        if not self.path.is_file():
            raise WorkspaceError(f"Workspace {self.name} is not installed")
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro", uri=True)) as db:
            db.execute("BEGIN")
            yield db

    def active(self, db):
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='p2o_workspace'").fetchone():
            raise WorkspaceError(f"Workspace {self.name} is not installed")
        row = db.execute("SELECT name, revision FROM p2o_workspace WHERE slot = 1").fetchone()
        if not row or row[0] != self.name:
            raise WorkspaceError("Database belongs to a different workspace")
        return row[1]

    def resolve(self, db, *, revision=None, snapshot_id=None) -> Revision:
        active = self.active(db)
        if snapshot_id is not None:
            # Multiple test revisions can describe the same immutable business inputs.
            row = db.execute(
                """SELECT revision, snapshot_id, metadata FROM p2o_packages WHERE snapshot_id = ?
                   ORDER BY revision = ? DESC, rowid DESC LIMIT 1""", (snapshot_id, active),
            ).fetchone()
            if row is None:
                raise SnapshotUnavailableError("Snapshot is unavailable in this workspace")
        else:
            row = db.execute(
                "SELECT revision, snapshot_id, metadata FROM p2o_packages WHERE revision = ?",
                (active if revision is None else revision,),
            ).fetchone()
            if row is None:
                raise WorkspaceError("Package revision is unavailable in this workspace")
        found, source, metadata = row
        result = Revision(source, metadata)
        if result.id != found:
            raise WorkspaceError("Package metadata does not match the installed revision")
        return result

    def activate(self, db, revision: Revision, *, install=False):
        """The caller writes the immutable snapshot in this same transaction."""
        if install:
            if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='p2o_workspace'").fetchone():
                raise WorkspaceError("Workspace already exists. Use package replace")
            db.execute("""CREATE TABLE p2o_packages (
                revision TEXT PRIMARY KEY, snapshot_id TEXT NOT NULL REFERENCES snapshots(snapshot_id),
                metadata TEXT NOT NULL)""")
            db.execute("""CREATE TABLE p2o_workspace (
                slot INTEGER PRIMARY KEY CHECK(slot=1), name TEXT NOT NULL,
                revision TEXT NOT NULL REFERENCES p2o_packages(revision))""")
        else:
            self.active(db)
        db.execute("INSERT OR IGNORE INTO p2o_packages VALUES (?, ?, ?)",
                   (revision.id, revision.snapshot_id, revision.metadata))
        db.execute("""INSERT INTO p2o_workspace VALUES (1, ?, ?)
                      ON CONFLICT(slot) DO UPDATE SET revision = excluded.revision""", (self.name, revision.id))
        self.resolve(db)

    def history(self, db):
        self.active(db)
        rows = db.execute("SELECT revision, snapshot_id, metadata FROM p2o_packages ORDER BY rowid DESC")
        return [
            {"revision": key, "snapshot_id": snapshot, "version": json.loads(data)["manifest"]["version"]}
            for key, snapshot, data in rows
        ]
