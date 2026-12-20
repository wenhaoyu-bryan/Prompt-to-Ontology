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


class ApprovalRequired(WorkspaceError):
    pass


@dataclass(frozen=True)
class Revision:
    snapshot_id: str
    metadata: str

    @property
    def id(self):
        return sha256(f"{self.snapshot_id}\0{self.metadata}".encode()).hexdigest()


class Workspace:
    @staticmethod
    def valid_name(name: str) -> bool:
        return re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,62}", name) is not None

    def __init__(self, name: str):
        if not self.valid_name(name):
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

    def generation(self, db):
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='p2o_activations'").fetchone():
            return 0
        return db.execute("SELECT coalesce(max(id), 0) FROM p2o_activations").fetchone()[0]

    def activations(self, db):
        if not self.generation(db):
            return []
        rows = db.execute("SELECT kind, previous, revision, created_at FROM p2o_activations ORDER BY id DESC LIMIT 100")
        return [dict(kind=kind, previous=old, revision=new, created_at=at) for kind, old, new, at in rows]

    def activate(self, db, revision: Revision, *, install=False, operation="replace"):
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
        previous = None if install else self.active(db)
        db.execute("INSERT OR IGNORE INTO p2o_packages VALUES (?, ?, ?)",
                   (revision.id, revision.snapshot_id, revision.metadata))
        db.execute("""INSERT INTO p2o_workspace VALUES (1, ?, ?)
                      ON CONFLICT(slot) DO UPDATE SET revision = excluded.revision""", (self.name, revision.id))
        self.resolve(db)
        # Old installations remain readable. Never guess the order of historical rollbacks.
        db.execute("""CREATE TABLE IF NOT EXISTS p2o_activations (
            id INTEGER PRIMARY KEY, kind TEXT NOT NULL, previous TEXT, revision TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')))""")
        db.execute("INSERT INTO p2o_activations (kind, previous, revision) VALUES (?,?,?)",
                   ("install" if install else operation, previous, revision.id))

    def approved(self, db, *, snapshot_id=None):
        """Only explicit CLI approvals are visible, including for historical queries."""
        self.active(db)
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='p2o_approvals'").fetchone():
            return None
        if snapshot_id is None:
            row = db.execute("SELECT revision FROM p2o_approvals ORDER BY id DESC LIMIT 1").fetchone()
        else:
            row = db.execute(
                """SELECT a.revision FROM p2o_approvals a JOIN p2o_packages p USING (revision)
                   WHERE p.snapshot_id = ? ORDER BY a.id DESC LIMIT 1""", (snapshot_id,),
            ).fetchone()
            if row is None:
                raise SnapshotUnavailableError("Snapshot is not available in the approved history")
        return row[0] if row else None

    def approved_snapshots(self, db):
        """Unique inputs, most recent approval first. Call after resolving an approval."""
        rows = db.execute("""SELECT p.snapshot_id FROM p2o_approvals a JOIN p2o_packages p USING (revision)
                             GROUP BY p.snapshot_id ORDER BY MAX(a.id) DESC""")
        return [row[0] for row in rows]

    def approve(self, db, revision: str):
        if self.active(db) != revision:
            raise WorkspaceError("The reviewed revision is not active. Review package show again")
        db.execute("""CREATE TABLE IF NOT EXISTS p2o_approvals (
            id INTEGER PRIMARY KEY, revision TEXT NOT NULL REFERENCES p2o_packages(revision),
            approved_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)""")
        if self.approved(db) != revision:
            db.execute("INSERT INTO p2o_approvals (revision) VALUES (?)", (revision,))

    def history(self, db):
        self.active(db)
        rows = db.execute("SELECT revision, snapshot_id, metadata FROM p2o_packages ORDER BY rowid DESC")
        return [
            {"revision": key, "snapshot_id": snapshot, "version": json.loads(data)["manifest"]["version"]}
            for key, snapshot, data in rows
        ]
