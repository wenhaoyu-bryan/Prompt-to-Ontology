"""One installation and execution path for trusted, built-in package adapters."""

import json
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from .declarative import FILENAME, RuleSet
from .execution import ExecutionRequest, Scope, execute
from .storage import SnapshotRecord, SnapshotStore
from .workspace import ApprovalRequired, Revision, Workspace, WorkspaceError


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


def canonical(model: BaseModel, *, exclude=None) -> str:
    data = model.model_dump(mode="json", exclude=exclude)
    return json.dumps(data, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def check_files(directory: Path, names) -> None:
    for name in names:
        path = directory / name
        if path.is_symlink() or (path.exists() and not path.is_file()):
            raise ValueError(f"Expected an ordinary package file: {name}")


def _unique_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate key in {FILENAME}: {key}")
        result[key] = value
    return result


def read_rule_file(path: Path, fields) -> RuleSet:
    check_files(path.parent, [path.name])
    with path.open("rb") as stream:
        content = stream.read(65537)
    if len(content) > 65536:
        raise ValueError(f"{FILENAME} exceeds 64 KiB")
    try:
        data = json.loads(content.decode("utf-8"), object_pairs_hook=_unique_keys)
    except (RecursionError, json.JSONDecodeError) as exc:
        raise ValueError(f"Invalid {FILENAME}: {exc}") from None
    rules = RuleSet.model_validate(data).validate_fields(fields)
    for rule in rules.rules:
        if rule.when is None and "when" in rule.model_fields_set:
            raise ValueError(f"{rule.id}.when: supply a condition or omit when for all subjects")
    return rules


def read_rules(directory: Path, fields) -> RuleSet | None:
    try:
        return read_rule_file(directory / FILENAME, fields)
    except FileNotFoundError:
        return None


def bound_mapping(mapping: str, rules: RuleSet | None) -> str:
    # The snapshot hashes the mapping as well as its payload. Keep old identities and
    # the retail offset index intact. Older workspace readers reject unfamiliar mappings.
    return f"{mapping}+rules-v1.{rules.digest}" if rules else mapping


class PackageMaterial(BaseModel):
    manifest: Manifest
    decision_rules: RuleSet | None = None

    def revision_for(self, snapshot_id):
        exclude = {"decision_rules"} if self.decision_rules is None else None
        return Revision(snapshot_id, canonical(self, exclude=exclude))

    def verify_mapping(self, record, fields):
        if self.decision_rules:
            self.decision_rules.validate_fields(fields)
        if record.mapping_version != bound_mapping(self.manifest.mapping_version, self.decision_rules):
            raise WorkspaceError("Incompatible input mapping or decision rules")

    def with_rules(self, record, rules):
        # Reuse the exact bytes read for the baseline, even if the files change mid-preview.
        mapping = bound_mapping(self.manifest.mapping_version, rules)
        return SnapshotRecord.build(mapping, record.payload), self.model_copy(update={"decision_rules": rules})

    def rule_details(self):
        if self.decision_rules is None:
            return {}
        return {"decision_rules": self.decision_rules.model_dump(exclude_none=True)}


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

    def approved_package(self, db, snapshot_id=None, subject_ids=()):
        revision = self.workspace.approved(db, snapshot_id=snapshot_id)
        if revision is None:
            raise ApprovalRequired("No revision approved for sharing in this workspace")
        return self._load(db, revision=revision, subject_ids=subject_ids)

    def inspect(self, *, test: bool):
        with self.workspace.reader() as db:
            package = self._load(db)
            if test:
                return {**package.describe(), "tests": package.test()}
            return {**package.describe(), "history": self.workspace.history(db),
                    "approved_revision": self.workspace.approved(db)}

    def approve(self, revision: str):
        """Retest and promote the exact reviewed revision in a single write transaction."""
        if not self.workspace.path.is_file():
            raise WorkspaceError("Workspace is not installed")
        with self.store.writer() as db:
            package = self._load(db)
            tests = package.test()
            self.workspace.approve(db, revision)
        return {**package.describe(), "tests": tests, "approved_revision": revision}

    def rollback(self, revision: str):
        if not self.workspace.path.is_file():
            raise WorkspaceError("Workspace is not installed")
        with self.store.writer() as db:
            package = self._load(db, revision=revision)
            tests = package.test()
            self.workspace.activate(db, package.revision, operation="rollback")
        return {**package.describe(), "tests": tests}

    @classmethod
    def check_source(cls, request: ExecutionRequest, directory: Path | None, db: Path | None):
        def resolve(pin):
            return cls.bind_source(directory, db, pin, request.subject_ids)

        return execute(request, scope=cls.domain, evaluation_version=cls.evaluation_version, resolve=resolve)

    def check(self, request: ExecutionRequest, *, approved=False):
        def resolve(pin):
            with self.workspace.reader() as db:
                if approved:
                    package = self.approved_package(db, pin, request.subject_ids)
                else:
                    package = self._load(db, snapshot_id=pin, subject_ids=request.subject_ids)
                return package.bind()

        return execute(request, scope=self.scope, evaluation_version=self.evaluation_version, resolve=resolve)
