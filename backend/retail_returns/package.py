"""The Retail Returns business package contains data and tests, never executable code."""

from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from p2o.packages import Manifest as BaseManifest, PackageWorkspace, acceptance_report, canonical, check_files
from p2o.workspace import Revision, WorkspaceError

from .examples import ReviewInputs, read_examples
from .service import (
    EVALUATION_VERSION, EVENTS, MAPPING_VERSION, ORDERS, ORDER_LINES, POLICIES, RETURN_ELIGIBILITY,
    Eligibility, FulfillmentEvent, Order, OrderLine, OrderLineNotFoundError, PolicyBook, PolicyVersion,
    ReturnBeforeOrderError, StoredSnapshot, bind_returns,
    build_snapshot, load_inputs, read_dataset, read_snapshot,
)
from .snapshots import SnapshotStore


class Manifest(BaseManifest):
    name: Literal["retail-returns"]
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
        return Revision(self.snapshot.snapshot_id, canonical(self.material))

    @property
    def record(self):
        return self.snapshot.record

    def bind(self):
        provenance = self.snapshot.provenance()
        return provenance, bind_returns(self.snapshot.dataset, provenance)

    @classmethod
    def restore(cls, record, metadata, store, db, subject_ids):
        material = Material.model_validate_json(metadata)
        if record.mapping_version != material.manifest.mapping_version:
            raise WorkspaceError("Incompatible input mapping")
        return cls(load_inputs(store, record, subject_ids, connection=db), material)

    @classmethod
    def read(cls, directory: Path):
        files = ("p2o.json", ORDERS, ORDER_LINES, EVENTS, POLICIES, "questions.json", "rules.json", "gold.json")
        check_files(directory, files)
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
        return acceptance_report(len(questions), total, total if gold else 0, failures)

    def describe(self):
        return {
            "package": self.material.manifest.name,
            "version": self.material.manifest.version,
            "revision": self.revision.id,
            "shop": self.snapshot.dataset.policies.shop,
            "order_lines": len(self.snapshot.dataset.order_lines),
            **self.snapshot.provenance().model_dump(),
        }


class ReturnsWorkspace(PackageWorkspace):
    domain = RETURN_ELIGIBILITY
    evaluation_version = EVALUATION_VERSION
    package_type = Package
    store_type = SnapshotStore

    @staticmethod
    def bind_source(directory, db, pin, subject_ids):
        if directory is not None:
            snapshot = build_snapshot(read_dataset(directory))
        else:
            snapshot = read_snapshot(SnapshotStore(db), pin, line_ids=subject_ids)
        provenance = snapshot.provenance()
        return provenance, bind_returns(snapshot.dataset, provenance)
