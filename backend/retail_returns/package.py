"""The Retail Returns business package contains data and tests, never executable code."""

from dataclasses import dataclass
import json
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from p2o.execution import ExecutionRequest, Scope
from p2o.workspace import Revision, Workspace, WorkspaceError

from .examples import ReviewInputs, read_examples
from .service import (
    EVALUATION_VERSION, EVENTS, MAPPING_VERSION, ORDERS, ORDER_LINES, POLICIES, RETURN_ELIGIBILITY,
    Eligibility, FulfillmentEvent, Order, OrderLine, OrderLineNotFoundError, PolicyBook, PolicyVersion,
    ReturnBeforeOrderError, StoredSnapshot, bind_returns,
    build_snapshot, check_returns, load_inputs, read_dataset,
)
from .snapshots import SnapshotStore


class AcceptanceError(ValueError):
    def __init__(self, failures):
        super().__init__(f"{len(failures)} acceptance mismatch(es)")
        self.failures = failures


class Manifest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    format: Literal["p2o.package.v1"]
    name: Literal["retail-returns"]
    version: str = Field(pattern=r"^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$")
    capability: Literal["return-eligibility"]
    mapping_version: Literal[MAPPING_VERSION]
    evaluation_version: Literal[EVALUATION_VERSION]


class Answer(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str
    lines: list[dict] = Field(min_length=1)


class Answers(BaseModel):
    model_config = ConfigDict(extra="forbid")
    answers: list[Answer] = Field(min_length=1)


class Material(BaseModel):
    manifest: Manifest
    review: ReviewInputs
    gold: Answers | None

    def serialize(self):
        return json.dumps(self.model_dump(mode="json"), sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def _actual(row: Eligibility):
    """Project a real decision onto the public acceptance fixture format."""
    data = row.model_dump(mode="json")
    return {
        "order_line_id": row.order_line_id,
        "status": row.status,
        "reason_code": row.reason_code,
        "policy_id": row.policy.policy_id,
        "return_window_days": row.policy.return_window_days,
        "elapsed_days": row.elapsed_days,
        "deadline_at": data["deadline_at"],
        "evidence": {
            "order_id": row.evidence.order.record_id,
            "order_line_id": row.evidence.order_line.record_id,
            "delivery_event_id": row.evidence.delivery.record_id if row.evidence.delivery else None,
            "policy_id": row.evidence.policy.record_id,
        },
        # The original gold format predates the API's delivery_event spelling.
        "missing_evidence": ["delivered_event" if item == "delivery_event" else item for item in row.missing_evidence],
    }


@dataclass(frozen=True)
class Package:
    snapshot: StoredSnapshot
    material: Material

    @property
    def revision(self):
        return Revision(self.snapshot.snapshot_id, self.material.serialize())

    @classmethod
    def read(cls, directory: Path):
        files = ("p2o.json", ORDERS, ORDER_LINES, EVENTS, POLICIES, "questions.json", "rules.json", "gold.json")
        for name in files:
            path = directory / name
            if path.is_symlink() or (path.exists() and not path.is_file()):
                raise ValueError(f"Expected an ordinary package file: {name}")
        manifest = Manifest.model_validate_json((directory / "p2o.json").read_bytes())
        snapshot = build_snapshot(read_dataset(directory))
        review = read_examples(directory, strict=True)
        if review.manifest:
            fields = {
                ORDERS: set(Order.model_fields), ORDER_LINES: set(OrderLine.model_fields),
                EVENTS: set(FulfillmentEvent.model_fields),
                POLICIES: set(PolicyBook.model_fields) | {f"versions[].{key}" for key in PolicyVersion.model_fields},
            }
            for rule in review.manifest.rules:
                for source in rule.sources:
                    missing = set(source.fields) - fields[source.file]
                    if missing:
                        raise ValueError(f"Unknown fields in {rule.id} for {source.file}: {sorted(missing)}")
        gold = directory / "gold.json"
        answers = Answers.model_validate_json(gold.read_bytes()) if gold.exists() else None
        return cls(snapshot, Material(manifest=manifest, review=review, gold=answers))

    def test(self):
        questions = self.material.review.questions
        gold = self.material.gold
        expected = {answer.id: answer.lines for answer in gold.answers} if gold else {}
        if gold and (len(expected) != len(gold.answers) or set(expected) != {q.id for q in questions}):
            raise ValueError("gold.json must cover every question exactly once")
        decide = bind_returns(self.snapshot.dataset, self.snapshot.provenance())
        failures = []
        total = 0
        for question in questions:
            lines = expected.get(question.id, [])
            if gold and [line.get("order_line_id") for line in lines] != list(question.order_line_ids):
                raise ValueError(f"Expected line IDs do not match {question.id}")
            for i, key in enumerate(question.order_line_ids):
                total += 1
                case = {"question_id": question.id, "order_line_id": key}
                try:
                    row = decide(key, question.requested_at)
                except (OrderLineNotFoundError, ReturnBeforeOrderError) as exc:
                    failures.append({**case, "error": str(exc)})
                    continue
                if gold:
                    actual = _actual(row)
                    fields = sorted(k for k in set(actual) | set(lines[i])
                                    if k not in actual or k not in lines[i] or actual[k] != lines[i][k])
                    if fields:
                        failures.append({**case, "fields": fields, "actual": actual})
        if failures:
            raise AcceptanceError(failures)
        return {
            "status": "passed" if gold else "validation_only",
            "questions": len(questions), "lines_checked": total, "asserted": total if gold else 0,
        }

    def describe(self):
        return {
            "package": self.material.manifest.name,
            "version": self.material.manifest.version,
            "revision": self.revision.id,
            "shop": self.snapshot.dataset.policies.shop,
            "order_lines": len(self.snapshot.dataset.order_lines),
            **self.snapshot.provenance().model_dump(),
        }


class ReturnsWorkspace:
    def __init__(self, name: str):
        self.workspace = Workspace(name)
        self.store = SnapshotStore(self.workspace.path)
        self.scope = Scope(name, RETURN_ELIGIBILITY.capability, RETURN_ELIGIBILITY.subject_type)

    def publish(self, directory: Path, *, install: bool):
        if install and self.workspace.path.exists():
            raise WorkspaceError("Workspace already exists. Use package replace")
        if not install and not self.workspace.path.is_file():
            raise WorkspaceError("Install this workspace before replacing its package")
        package = Package.read(directory)
        tests = package.test()
        revision = package.revision
        with self.workspace.destination(install) as path, SnapshotStore(path).writer() as db:
            if not install:
                self.workspace.active(db)
            self.store.save_record(db, package.snapshot.record)
            self.workspace.activate(db, revision, install=install)
        return {**package.describe(), "tests": tests}

    def _load(self, db, *, revision=None, snapshot_id=None, line_ids=()):
        ref = self.workspace.resolve(db, revision=revision, snapshot_id=snapshot_id)
        material = Material.model_validate_json(ref.metadata)
        record = self.store.read_record(db, ref.snapshot_id)
        if record is None or record.mapping_version != material.manifest.mapping_version:
            raise WorkspaceError("Installed package inputs are missing or incompatible")
        return Package(load_inputs(self.store, record, line_ids, connection=db), material)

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

    def check(self, request: ExecutionRequest):
        def resolve(pin):
            with self.workspace.reader() as db:
                return self._load(db, snapshot_id=pin, line_ids=request.subject_ids).snapshot

        return check_returns(request, resolve, scope=self.scope)
