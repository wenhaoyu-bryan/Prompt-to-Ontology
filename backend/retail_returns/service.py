"""Validate, snapshot and evaluate Retail Returns business inputs."""

import csv
from dataclasses import dataclass
from functools import partial
import json
from datetime import datetime, timedelta
from pathlib import Path
from typing import Annotated, Callable, Literal, get_origin
from urllib.parse import urlencode

from pydantic import PrivateAttr, AwareDatetime, BaseModel, Field, model_validator

from p2o.declarative import Fact, RuleSet, RuleTrace
from p2o.execution import (
    EvaluationVersionUnavailableError,
    ExecutionRequest,
    ExecutionResult,
    Scope,
    SnapshotProvenance,
    SnapshotRequestError,
    SnapshotUnavailableError,
    SubjectNotFoundError,
    execute,
)

from p2o.rules import Requirement, decide

from .examples import ReviewInputs, read_examples, read_legacy_examples
from .fields import Key, UtcTimestamp, require_unique, require_utc
from .snapshots import SnapshotRecord, SnapshotStore


ORDERS = "orders.csv"
ORDER_LINES = "order_lines.csv"
EVENTS = "fulfillment_events.csv"
POLICIES = "policies.json"
ORDER_LINE_NOT_FOUND = "Order line not found"
# Bump these separately when changing source bindings or evaluation behavior.
MAPPING_VERSION = "retail-returns-csv-v1"
EVALUATION_VERSION = "retail-returns-v1"
RETURN_ELIGIBILITY = Scope("retail-returns", "return-eligibility", "OrderLine")

RULE_FIELDS = {
    "sku": Fact(kind="string", description="Product SKU at purchase"),
    "policy_id": Fact(kind="string", description="Policy selected at purchase"),
    "final_sale_at_purchase": Fact(kind="boolean", description="Final-sale flag on the order line"),
    "return_window_days": Fact(kind="number", description="Base policy window in days"),
    "elapsed_days": Fact(kind="number", description="Fractional days since delivery", missing_key="delivery_event"),
}


class Order(BaseModel):
    order_id: Key
    ordered_at: UtcTimestamp


class OrderLine(BaseModel):
    order_line_id: Key
    order_id: Key
    sku: Key
    product_name: Key
    final_sale_at_purchase: bool


class FulfillmentEvent(BaseModel):
    event_id: Key
    order_line_id: Key
    event_type: Literal["shipped", "delivered"]
    event_at: UtcTimestamp


class PolicyVersion(BaseModel):
    policy_id: Key
    effective_from: UtcTimestamp
    return_window_days: Annotated[int, Field(strict=True, ge=0)]
    final_sale_excluded: bool


class PolicyBook(BaseModel):
    shop: Key
    timezone: Literal["UTC"]
    policy_selected_by: Literal["ordered_at"]
    window_start_event: Literal["delivered"]
    deadline_inclusive: Literal[True]
    versions: Annotated[list[PolicyVersion], Field(min_length=1)]


class SourceRecord(BaseModel):
    file: str
    record_id: str


class Evidence(BaseModel):
    order: SourceRecord
    order_line: SourceRecord
    delivery: SourceRecord | None
    policy: SourceRecord


class Eligibility(SnapshotProvenance):
    # Retain the executed checks for inspection without changing the public decision payload.
    _checks: tuple[Requirement, ...] = PrivateAttr(default=())

    order_id: str
    order_line_id: str
    sku: str
    product_name: str
    ordered_at: UtcTimestamp
    delivered_at: UtcTimestamp | None
    requested_at: UtcTimestamp
    final_sale_at_purchase: bool
    status: Literal["eligible", "ineligible", "unknown"]
    reason_code: Literal[
        "within_window", "outside_window", "missing_delivery", "final_sale", "before_delivery"
    ]
    elapsed_days: float | None
    deadline_at: UtcTimestamp | None
    policy: PolicyVersion
    evidence: Evidence
    missing_evidence: list[Literal["delivery_event"]]
    web_path: str

    @property
    def subject_id(self) -> str:
        return self.order_line_id


class ConfiguredEligibility(Eligibility):
    reason_code: str
    missing_evidence: list[str]
    failed_requirements: list[str]
    rule_evaluation: RuleTrace
    web_path: None = None


class Comparison(SnapshotProvenance):
    store: str
    requested_at: UtcTimestamp | None
    cases: list[Eligibility]


class OntologyField(BaseModel):
    name: str
    type: Literal["string", "datetime", "boolean", "integer", "enum"]


class OntologyObjectType(BaseModel):
    name: str
    source_file: str
    id_field: str
    fields: list[OntologyField]
    records: list[dict[str, str | int | bool]]


class RetailOntology(SnapshotProvenance):
    types: list[OntologyObjectType]
    policy_at_purchase: dict[str, str]


_ONTOLOGY_FIELD_TYPES = {str: "string", AwareDatetime: "datetime", bool: "boolean", int: "integer", Literal: "enum"}


def ontology_object_type(record_type, source_file, id_field, records):
    return OntologyObjectType(
        name=record_type.__name__,
        source_file=source_file,
        id_field=id_field,
        fields=[OntologyField(name=name, type=_ONTOLOGY_FIELD_TYPES[get_origin(field.annotation) or field.annotation])
                for name, field in record_type.model_fields.items()],
        records=[record.model_dump(mode="json") for record in records],
    )


class OrderLineNotFoundError(SubjectNotFoundError):
    pass


class RecordNotFoundError(LookupError):
    pass


class ReturnBeforeOrderError(SnapshotRequestError):
    pass


def policy_at_purchase(versions: list[PolicyVersion], ordered_at: datetime) -> PolicyVersion:
    return max(
        (policy for policy in versions if policy.effective_from <= ordered_at),
        key=lambda policy: policy.effective_from,
    )


class Dataset(BaseModel):
    orders: dict[str, Order]
    order_lines: dict[str, OrderLine]
    events: dict[str, FulfillmentEvent]
    policies: PolicyBook

    @model_validator(mode="after")
    def validate_references(self):
        require_unique([p.policy_id for p in self.policies.versions], "policy ID")
        require_unique([p.effective_from for p in self.policies.versions], "policy effective time")
        first_policy = min(p.effective_from for p in self.policies.versions)
        for line in self.order_lines.values():
            order = self.orders.get(line.order_id)
            if order is None:
                raise ValueError(f"Unknown order {line.order_id} on {line.order_line_id}")
            if order.ordered_at < first_policy:
                raise ValueError(f"No policy applies to {order.order_id}")
        delivered = {}
        for event in self.events.values():
            line = self.order_lines.get(event.order_line_id)
            if line is None:
                raise ValueError(f"Unknown order line {event.order_line_id} on {event.event_id}")
            if event.event_at < self.orders[line.order_id].ordered_at:
                raise ValueError(f"Fulfillment event {event.event_id} precedes its order")
            if event.event_type == "delivered":
                if event.order_line_id in delivered:
                    raise ValueError(f"Duplicate delivery for {event.order_line_id}")
                delivered[event.order_line_id] = event.event_at
        for event in self.events.values():
            delivery_time = delivered.get(event.order_line_id)
            if event.event_type == "shipped" and delivery_time and event.event_at > delivery_time:
                raise ValueError(f"Shipment {event.event_id} occurs after delivery")
        return self

    def related_lines(self, node: str, node_type: str | None) -> list[str]:
        """Resolve an object within this snapshot, including every line on an order."""
        collections = {
            "OrderLine": self.order_lines,
            "FulfillmentEvent": self.events,
            "Order": self.orders,
            "PolicyVersion": {policy.policy_id: policy for policy in self.policies.versions},
        }
        matches = [kind for kind, records in collections.items()
                   if (node_type is None or kind == node_type) and node in records]
        if not matches:
            raise RecordNotFoundError("Record not found in this snapshot")
        if len(matches) != 1:
            raise SnapshotRequestError("Specify node_type for an ambiguous record ID")
        kind = matches[0]
        if kind == "OrderLine":
            return [node]
        if kind == "FulfillmentEvent":
            return [self.events[node].order_line_id]
        if kind == "Order":
            return [line.order_line_id for line in self.order_lines.values() if line.order_id == node]
        return [
            line.order_line_id for line in self.order_lines.values()
            if policy_at_purchase(self.policies.versions, self.orders[line.order_id].ordered_at).policy_id == node
        ]

    def validate_deadlines(self) -> None:
        for event in self.events.values():
            if event.event_type != "delivered":
                continue
            line = self.order_lines[event.order_line_id]
            policy = policy_at_purchase(self.policies.versions, self.orders[line.order_id].ordered_at)
            try:
                event.event_at + timedelta(days=policy.return_window_days)
            except OverflowError:
                raise ValueError(
                    f"Return deadline for {line.order_line_id} under policy {policy.policy_id} "
                    "exceeds the supported date range"
                ) from None


def read_csv(path, id_field, record_type):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream, strict=True)
        headers = reader.fieldnames or []
        missing = record_type.model_fields.keys() - set(headers)
        if missing:
            raise ValueError(f"Missing columns in {path.name}: {', '.join(sorted(missing))}")
        if set(headers) != record_type.model_fields.keys() or len(set(headers)) != len(headers):
            raise ValueError(f"Unexpected headers in {path.name}")
        records = {}
        for row in reader:
            if None in row:
                raise ValueError(f"Extra cells in {path.name} row {reader.line_num}")
            record = record_type.model_validate(row)
            record_id = row[id_field]
            if record_id in records:
                raise ValueError(f"Duplicate {id_field} {record_id} in {path.name}")
            records[record_id] = record
        return records


def read_dataset(source_dir: Path) -> Dataset:
    dataset = Dataset(
        orders=read_csv(source_dir / ORDERS, "order_id", Order),
        order_lines=read_csv(source_dir / ORDER_LINES, "order_line_id", OrderLine),
        events=read_csv(source_dir / EVENTS, "event_id", FulfillmentEvent),
        policies=PolicyBook.model_validate_json((source_dir / POLICIES).read_bytes()),
    )
    dataset.validate_deadlines()
    return dataset


@dataclass(frozen=True)
class StoredSnapshot:
    record: SnapshotRecord
    dataset: Dataset

    @property
    def snapshot_id(self) -> str:
        return self.record.snapshot_id

    @property
    def mapping_version(self) -> str:
        return self.record.mapping_version

    def provenance(self) -> SnapshotProvenance:
        return SnapshotProvenance(
            snapshot_id=self.snapshot_id,
            mapping_version=self.mapping_version,
            evaluation_version=EVALUATION_VERSION,
        )


def build_snapshot(dataset: Dataset, mapping_version: str = MAPPING_VERSION) -> StoredSnapshot:
    payload = json.dumps(dataset.model_dump(mode="json"), ensure_ascii=False, separators=(",", ":"), sort_keys=True)
    return StoredSnapshot(SnapshotRecord.build(mapping_version, payload), dataset)


def evaluate(
    dataset: Dataset,
    line_id: str,
    requested_at: datetime,
    *,
    provenance: SnapshotProvenance | None = None,
) -> Eligibility:
    """One-off evaluation, including in-memory edits to source events."""
    if provenance is None:
        provenance = build_snapshot(dataset).provenance()
    return bind_returns(dataset, provenance)(line_id, requested_at)


def bind_returns(
    dataset: Dataset, provenance: SnapshotProvenance, *, rules: RuleSet | None = None,
) -> Callable[[str, datetime], Eligibility]:
    """Index the actual inputs for this operation. A draft may replace the original event collection."""
    deliveries = {
        event.order_line_id: event for event in dataset.events.values() if event.event_type == "delivered"
    }
    return partial(_evaluate, dataset, deliveries=deliveries, provenance=provenance, rules=rules)


def _evaluate(
    dataset: Dataset, line_id: str, requested_at: datetime, *,
    deliveries: dict[str, FulfillmentEvent], provenance: SnapshotProvenance, rules: RuleSet | None,
) -> Eligibility:
    requested_at = require_utc(requested_at)
    line = dataset.order_lines.get(line_id)
    if line is None:
        raise OrderLineNotFoundError(ORDER_LINE_NOT_FOUND)
    order = dataset.orders[line.order_id]
    if requested_at < order.ordered_at:
        raise ReturnBeforeOrderError("Return request precedes its order")
    policy = policy_at_purchase(dataset.policies.versions, order.ordered_at)
    delivery = deliveries.get(line_id)
    delivered_at = delivery.event_at if delivery else None
    deadline = delivered_at + timedelta(days=policy.return_window_days) if delivered_at else None
    elapsed_days = (requested_at - delivered_at) / timedelta(days=1) if delivered_at else None
    requirements = [
        Requirement("returnable_item", not (policy.final_sale_excluded and line.final_sale_at_purchase), "final_sale"),
        Requirement("delivery_event", True if delivery else None, "missing_delivery", "missing_delivery"),
    ]
    if delivered_at is not None:
        requirements.extend([
            Requirement("delivered_by_request", requested_at >= delivered_at, "before_delivery"),
            Requirement("return_window", requested_at <= deadline, "outside_window"),
        ])
    trace = None
    if rules:
        trace = rules.evaluate({
            "sku": line.sku, "policy_id": policy.policy_id, "final_sale_at_purchase": line.final_sale_at_purchase,
            "return_window_days": policy.return_window_days, "elapsed_days": elapsed_days,
        })
        requirements.extend(trace.requirements())
    verdict = decide(requirements, allow="eligible", deny="ineligible", success="within_window")
    query = urlencode({
        "order_line_id": line.order_line_id,
        "requested_at": requested_at.isoformat().replace("+00:00", "Z"),
        "snapshot_id": provenance.snapshot_id,
        "evaluation_version": provenance.evaluation_version,
    })
    output = ConfiguredEligibility if trace else Eligibility
    result = output(
        **line.model_dump(),
        **provenance.model_dump(),
        ordered_at=order.ordered_at,
        delivered_at=delivered_at,
        requested_at=requested_at,
        status=verdict.status,
        reason_code=verdict.reason_code,
        elapsed_days=elapsed_days,
        deadline_at=deadline,
        policy=policy,
        evidence=Evidence(
            order=SourceRecord(file=ORDERS, record_id=order.order_id),
            order_line=SourceRecord(file=ORDER_LINES, record_id=line.order_line_id),
            delivery=SourceRecord(file=EVENTS, record_id=delivery.event_id) if delivery else None,
            policy=SourceRecord(file=POLICIES, record_id=policy.policy_id),
        ),
        missing_evidence=trace.missing_evidence(verdict.missing, RULE_FIELDS) if trace else list(verdict.missing),
        web_path=None if trace else f"/returns?{query}",
        **({"failed_requirements": list(verdict.failed), "rule_evaluation": trace} if trace else {}),
    )
    result._checks = tuple(requirements)
    return result


def load_inputs(
    store: SnapshotStore, record: SnapshotRecord, line_ids: tuple[str, ...], *, connection=None,
) -> StoredSnapshot:
    # Always verify the full snapshot ID before consulting the optional decision index.
    subset = store.decision_inputs(record, line_ids, connection=connection)
    dataset = Dataset.model_validate_json(record.payload) if subset is None else Dataset.model_validate(subset)
    return StoredSnapshot(record, dataset)


def read_snapshot(
    store: SnapshotStore, snapshot_id: str | None, *, line_ids: tuple[str, ...] = (),
) -> StoredSnapshot:
    """Read only an existing active or pinned snapshot, even on an empty installation."""
    record = store.read(snapshot_id)
    if record is None:
        raise SnapshotUnavailableError("This Retail Returns snapshot is unavailable")
    return load_inputs(store, record, line_ids)


def check_returns(
    request: ExecutionRequest, load: Callable[[str | None], StoredSnapshot], *, scope: Scope = RETURN_ELIGIBILITY,
) -> ExecutionResult[Eligibility]:
    def resolve(snapshot_id: str | None):
        snapshot = load(snapshot_id)
        provenance = snapshot.provenance()
        return provenance, bind_returns(snapshot.dataset, provenance)

    return execute(request, scope=scope, evaluation_version=EVALUATION_VERSION, resolve=resolve)


def describe_ontology(snapshot: StoredSnapshot) -> RetailOntology:
    dataset = snapshot.dataset
    order_ids_with_lines = {line.order_id for line in dataset.order_lines.values()}
    return RetailOntology(
        **snapshot.provenance().model_dump(),
        types=[
            ontology_object_type(Order, ORDERS, "order_id", dataset.orders.values()),
            ontology_object_type(OrderLine, ORDER_LINES, "order_line_id", dataset.order_lines.values()),
            ontology_object_type(FulfillmentEvent, EVENTS, "event_id", dataset.events.values()),
            ontology_object_type(PolicyVersion, POLICIES, "policy_id", dataset.policies.versions),
        ],
        policy_at_purchase={
            order.order_id: policy_at_purchase(dataset.policies.versions, order.ordered_at).policy_id
            for order in dataset.orders.values() if order.order_id in order_ids_with_lines
        },
    )


class RetailReturnsService:
    def __init__(self, sample_dir: Path, snapshot_path: Path):
        self.sample_dir = sample_dir
        self.legacy_snapshot_path = snapshot_path.with_suffix(".json")
        database_path = snapshot_path.with_suffix(".sqlite3") if snapshot_path.suffix == ".json" else snapshot_path
        self.store = SnapshotStore(database_path)

    def _read_legacy(self) -> SnapshotRecord | None:
        try:
            payload = self.legacy_snapshot_path.read_bytes()
        except FileNotFoundError:
            return None
        dataset = Dataset.model_validate_json(payload)
        dataset.validate_deadlines()
        # Pre-split links hashed the original comparison as well as business data.
        original = json.loads(payload)
        if "comparison" in original:
            canonical = json.dumps(original, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
            return SnapshotRecord.build(MAPPING_VERSION, canonical)
        return build_snapshot(dataset).record

    def _initial_snapshot(self) -> tuple[SnapshotRecord, str | None]:
        legacy = self._read_legacy()
        if legacy is not None:
            return legacy, None
        return build_snapshot(read_dataset(self.sample_dir)).record, read_examples(self.sample_dir).serialize()

    def review_inputs(self, record: SnapshotRecord | None = None) -> ReviewInputs:
        # Inspecting requirements before the first import must not activate a dataset.
        if record is None:
            record = self.store.read() or self._read_legacy()
            if record is None:
                return read_examples(self.sample_dir)
        material = self.store.read_review(record.snapshot_id)
        if material is not None:
            return ReviewInputs.model_validate_json(material)
        legacy = json.loads(record.payload).get("comparison")
        return read_legacy_examples(legacy, self.sample_dir) if legacy else ReviewInputs()

    def import_dataset(self, source_dir: Path) -> Dataset:
        dataset = read_dataset(source_dir)
        self.store.activate(
            build_snapshot(dataset).record, self._read_legacy, review=read_examples(source_dir).serialize(),
        )
        return dataset

    def load_snapshot(
        self,
        snapshot_id: str | None = None,
        evaluation_version: str | None = None,
    ) -> StoredSnapshot:
        if (snapshot_id is None) != (evaluation_version is None):
            raise SnapshotRequestError("Provide both snapshot_id and evaluation_version to replay a decision")
        if snapshot_id is not None and evaluation_version != EVALUATION_VERSION:
            raise EvaluationVersionUnavailableError("This evaluation version is no longer available")
        return self._resolve(snapshot_id)

    def _resolve(self, snapshot_id: str | None, *, line_ids: tuple[str, ...] = ()) -> StoredSnapshot:
        if snapshot_id is not None:
            return read_snapshot(self.store, snapshot_id, line_ids=line_ids)
        record = self.store.load_active(self._initial_snapshot)
        return load_inputs(self.store, record, line_ids)

    def load(self) -> Dataset:
        return self.load_snapshot().dataset

    def ontology(self) -> RetailOntology:
        return describe_ontology(self.load_snapshot())

    def check_return_eligibility(
        self,
        order_line_id: str,
        requested_at: datetime,
        *,
        snapshot_id: str | None = None,
        evaluation_version: str | None = None,
    ) -> Eligibility:
        request = ExecutionRequest(
            RETURN_ELIGIBILITY, (order_line_id,), requested_at, snapshot_id, evaluation_version,
        )
        return check_returns(request, partial(self._resolve, line_ids=request.subject_ids)).decisions[0]

    def comparison(
        self, *, node: str | None = None, node_type: str | None = None, requested_at: datetime | None = None,
    ) -> Comparison:
        snapshot = self.load_snapshot()
        dataset = snapshot.dataset
        provenance = snapshot.provenance()
        if node_type is not None and node is None:
            raise SnapshotRequestError("Provide a node with node_type")
        if requested_at is not None and node is None:
            raise SnapshotRequestError("Select a record to supply a request time")
        line_ids = dataset.related_lines(node, node_type) if node is not None else []
        if requested_at is None:
            pair = self.review_inputs(snapshot.record).comparison_pair()
            if pair:
                candidate = pair[0].requested_at
                if node is None:
                    line_ids = [case.order_line_ids[0] for case in pair]
                if all(
                    line_id in dataset.order_lines
                    and dataset.orders[dataset.order_lines[line_id].order_id].ordered_at <= candidate
                    for line_id in line_ids
                ):
                    requested_at = candidate
        cases = []
        if requested_at is not None and line_ids:
            request = ExecutionRequest(RETURN_ELIGIBILITY, tuple(line_ids), requested_at)
            cases = list(check_returns(request, lambda _: snapshot).decisions)
        return Comparison(
            **provenance.model_dump(),
            store=dataset.policies.shop,
            requested_at=requested_at,
            cases=cases,
        )
