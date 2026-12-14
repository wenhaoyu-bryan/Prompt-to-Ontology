"""One installation and execution path for trusted, built-in package adapters."""

import json
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from .execution import ExecutionRequest, Scope, execute
from .storage import SnapshotStore
from .workspace import Revision, Workspace, WorkspaceError


class Manifest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    format: Literal["p2o.package.v1"]
    name: str
    version: str = Field(pattern=r"^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$")
    capability: str
    mapping_version: str
    evaluation_version: str


class AcceptanceError(ValueError):
    def __init__(self, failures):
        super().__init__(f"{len(failures)} acceptance mismatch(es)")
        self.failures = failures


def acceptance_report(questions: int, checked: int, asserted: int, failures: list[dict]):
    if failures:
        raise AcceptanceError(failures)
    return {
        "status": "passed" if asserted else "validation_only",
        "questions": questions, "lines_checked": checked, "asserted": asserted,
    }


def canonical(model: BaseModel) -> str:
    return json.dumps(model.model_dump(mode="json"), sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def check_files(directory: Path, names) -> None:
    for name in names:
        path = directory / name
        if path.is_symlink() or (path.exists() and not path.is_file()):
            raise ValueError(f"Expected an ordinary package file: {name}")


def manifest_name(directory: Path) -> str:
    check_files(directory, ["p2o.json"])
    return Manifest.model_validate_json((directory / "p2o.json").read_bytes()).name


def revision_name(revision: Revision) -> str:
    metadata = json.loads(revision.metadata)
    if not isinstance(metadata, dict):
        raise WorkspaceError("Invalid package metadata")
    return Manifest.model_validate(metadata.get("manifest")).name


def installed_name(name: str) -> str:
    workspace = Workspace(name)
    with workspace.reader() as db:
        return revision_name(workspace.resolve(db))


class PackageWorkspace:
    """Adapters own file formats, restore and binding. The lifecycle and pin checks are shared."""

    domain: Scope
    evaluation_version: str
    package_type: type
    store_type = SnapshotStore

    def __init__(self, name: str):
        self.workspace = Workspace(name)
        self.store = self.store_type(self.workspace.path)
        self.scope = Scope(name, self.domain.capability, self.domain.subject_type)

    def _require_domain(self, ref: Revision):
        if revision_name(ref) != self.domain.workspace:
            raise WorkspaceError("This workspace uses a different package type")

    def publish(self, directory: Path, *, install: bool):
        if install and self.workspace.path.exists():
            raise WorkspaceError("Workspace already exists. Use package replace")
        if not install and not self.workspace.path.is_file():
            raise WorkspaceError("Install this workspace before replacing its package")
        package = self.package_type.read(directory)
        tests = package.test()
        revision = package.revision
        with self.workspace.destination(install) as path, self.store_type(path).writer() as db:
            if not install:
                self._require_domain(self.workspace.resolve(db))
            self.store.save_record(db, package.record)
            self.workspace.activate(db, revision, install=install)
        return {**package.describe(), "tests": tests}

    def _load(self, db, *, revision=None, snapshot_id=None, subject_ids=()):
        ref = self.workspace.resolve(db, revision=revision, snapshot_id=snapshot_id)
        self._require_domain(ref)
        record = self.store.read_record(db, ref.snapshot_id)
        if record is None:
            raise WorkspaceError("Installed package inputs are missing")
        return self.package_type.restore(record, ref.metadata, self.store, db, subject_ids)

    def inspect(self, *, test: bool):
        with self.workspace.reader() as db:
            package = self._load(db)
            if test:
                return {**package.describe(), "tests": package.test()}
            return {**package.describe(), "history": self.workspace.history(db)}

    def rollback(self, revision: str):
        if not self.workspace.path.is_file():
            raise WorkspaceError("Workspace is not installed")
        with self.store.writer() as db:
            package = self._load(db, revision=revision)
            tests = package.test()
            self.workspace.activate(db, package.revision)
        return {**package.describe(), "tests": tests}

    @classmethod
    def check_source(cls, request: ExecutionRequest, directory: Path | None, db: Path | None):
        def resolve(pin):
            return cls.bind_source(directory, db, pin, request.subject_ids)

        return execute(request, scope=cls.domain, evaluation_version=cls.evaluation_version, resolve=resolve)

    def check(self, request: ExecutionRequest):
        def resolve(pin):
            with self.workspace.reader() as db:
                package = self._load(db, snapshot_id=pin, subject_ids=request.subject_ids)
                return package.bind()

        return execute(request, scope=self.scope, evaluation_version=self.evaluation_version, resolve=resolve)
