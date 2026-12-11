"""Import and evaluate the bundled return records independently of Pet Food."""

import csv
import json
from datetime import datetime, timedelta
from pathlib import Path
from threading import RLock
from typing import Annotated, Literal
from urllib.parse import urlencode

from pydantic import AfterValidator, AwareDatetime, BaseModel, Field, model_validator

from data_pipeline.persistence import atomic_write


ORDERS = "orders.csv"
ORDER_LINES = "order_lines.csv"
EVENTS = "fulfillment_events.csv"
POLICIES = "policies.json"
COMPARISON_IDS = ("RET-Q01", "RET-Q02")


def require_utc(value: datetime) -> datetime:
    if value.utcoffset() != timedelta(0):
        raise ValueError("Return records require UTC timestamps")
    return value


UtcTimestamp = Annotated[AwareDatetime, AfterValidator(require_utc)]
Key = Annotated[str, Field(min_length=1)]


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


class ComparisonRequest(BaseModel):
    id: Key
    order_line_ids: tuple[Key]
    requested_at: UtcTimestamp


class SourceRecord(BaseModel):
    file: str
    record_id: str


class Evidence(BaseModel):
    order: SourceRecord
    order_line: SourceRecord
    delivery: SourceRecord | None
    policy: SourceRecord


class Eligibility(BaseModel):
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


class Comparison(BaseModel):
    store: str
    requested_at: UtcTimestamp
    cases: list[Eligibility]


class OrderLineNotFoundError(LookupError):
    pass


class ReturnBeforeOrderError(ValueError):
    pass


def require_unique(values, label):
    if len(set(values)) != len(values):
        raise ValueError(f"Duplicate {label} in return dataset")


class Dataset(BaseModel):
    orders: dict[str, Order]
    order_lines: dict[str, OrderLine]
    events: dict[str, FulfillmentEvent]
    policies: PolicyBook
    comparison: tuple[ComparisonRequest, ComparisonRequest]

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
        requested_at = self.comparison[0].requested_at
        line_ids = []
        for request in self.comparison:
            line_id = request.order_line_ids[0]
            line = self.order_lines.get(line_id)
            if line is None:
                raise ValueError(f"Unknown comparison line {line_id}")
            if request.requested_at != requested_at:
                raise ValueError("Comparison cases must use one return request timestamp")
            if request.requested_at < self.orders[line.order_id].ordered_at:
                raise ValueError(f"Return request for {line_id} precedes its order")
            line_ids.append(line_id)
        require_unique(line_ids, "order line in the comparison")
        return self


def read_csv(path, id_field, record_type):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream, strict=True)
        headers = reader.fieldnames or []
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
    questions = json.loads((source_dir / "questions.json").read_text(encoding="utf-8"))["questions"]
    comparison = [row for row in questions if row["id"] in COMPARISON_IDS]
    if sorted(row["id"] for row in comparison) != sorted(COMPARISON_IDS):
        raise ValueError("Expected one record for each demo comparison question")
    return Dataset(
        orders=read_csv(source_dir / ORDERS, "order_id", Order),
        order_lines=read_csv(source_dir / ORDER_LINES, "order_line_id", OrderLine),
        events=read_csv(source_dir / EVENTS, "event_id", FulfillmentEvent),
        policies=PolicyBook.model_validate_json((source_dir / POLICIES).read_bytes()),
        comparison=tuple(sorted(comparison, key=lambda row: row["id"])),
    )


def evaluate(dataset: Dataset, line_id: str, requested_at: datetime) -> Eligibility:
    requested_at = require_utc(requested_at)
    line = dataset.order_lines.get(line_id)
    if line is None:
        raise OrderLineNotFoundError("Order line not found")
    order = dataset.orders[line.order_id]
    if requested_at < order.ordered_at:
        raise ReturnBeforeOrderError("Return request precedes its order")
    policy = max(
        (item for item in dataset.policies.versions if item.effective_from <= order.ordered_at),
        key=lambda item: item.effective_from,
    )
    delivery = next(
        (
            event for event in dataset.events.values()
            if event.order_line_id == line_id and event.event_type == "delivered"
        ),
        None,
    )
    delivered_at = delivery.event_at if delivery else None
    deadline = delivered_at + timedelta(days=policy.return_window_days) if delivered_at else None
    elapsed_days = (requested_at - delivered_at) / timedelta(days=1) if delivered_at else None
    if policy.final_sale_excluded and line.final_sale_at_purchase:
        status, reason = "ineligible", "final_sale"
    elif delivered_at is None:
        status, reason = "unknown", "missing_delivery"
    elif requested_at < delivered_at:
        status, reason = "ineligible", "before_delivery"
    elif requested_at <= deadline:
        status, reason = "eligible", "within_window"
    else:
        status, reason = "ineligible", "outside_window"
    query = urlencode({
        "order_line_id": line.order_line_id,
        "requested_at": requested_at.isoformat().replace("+00:00", "Z"),
    })
    return Eligibility(
        **line.model_dump(),
        ordered_at=order.ordered_at,
        delivered_at=delivered_at,
        requested_at=requested_at,
        status=status,
        reason_code=reason,
        elapsed_days=elapsed_days,
        deadline_at=deadline,
        policy=policy,
        evidence=Evidence(
            order=SourceRecord(file=ORDERS, record_id=order.order_id),
            order_line=SourceRecord(file=ORDER_LINES, record_id=line.order_line_id),
            delivery=SourceRecord(file=EVENTS, record_id=delivery.event_id) if delivery else None,
            policy=SourceRecord(file=POLICIES, record_id=policy.policy_id),
        ),
        missing_evidence=["delivery_event"] if delivery is None else [],
        web_path=f"/returns?{query}",
    )


class RetailReturnsService:
    def __init__(self, sample_dir: Path, snapshot_path: Path):
        self.sample_dir = sample_dir
        self.snapshot_path = snapshot_path
        self._lock = RLock()

    def import_dataset(self, source_dir: Path) -> Dataset:
        dataset = read_dataset(source_dir)
        content = dataset.model_dump_json(indent=2).encode("utf-8")
        with self._lock:
            current = self.snapshot_path.read_bytes() if self.snapshot_path.exists() else None
            if current != content:
                atomic_write(self.snapshot_path, content)
        return dataset

    def load(self) -> Dataset:
        with self._lock:
            if not self.snapshot_path.exists():
                self.import_dataset(self.sample_dir)
            return Dataset.model_validate_json(self.snapshot_path.read_bytes())

    def check_return_eligibility(self, order_line_id: str, requested_at: datetime) -> Eligibility:
        return evaluate(self.load(), order_line_id, requested_at)

    def comparison(self) -> Comparison:
        dataset = self.load()
        return Comparison(
            store=dataset.policies.shop,
            requested_at=dataset.comparison[0].requested_at,
            cases=[
                evaluate(dataset, case.order_line_ids[0], case.requested_at)
                for case in dataset.comparison
            ],
        )
