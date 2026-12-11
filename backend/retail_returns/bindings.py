"""Delivery bindings supported by the Retail Returns CSV adapter."""

from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict


class DeliveryRelationship(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    source_key: str
    target_key: str
    event_type: str


DELIVERY_RELATIONSHIP = DeliveryRelationship(
    source_key="order_lines.csv.order_line_id",
    target_key="fulfillment_events.csv.order_line_id",
    event_type="delivered",
)
DELIVERY_TIME = "fulfillment_events.csv.event_at"


class DeliveryBindings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    delivery_relationship: DeliveryRelationship | None = None
    delivery_time: str | None = None


class DeliveryBindingIssue(BaseModel):
    id: Literal["delivery_relationship", "delivery_time"]
    code: Literal["delivery_relationship_unbound", "delivery_time_unbound"]
    message_en: str
    message_zh: str


class DeliveryBindingError(Exception):
    def __init__(self, issues: list[DeliveryBindingIssue]):
        self.issues = issues
        super().__init__("Delivery bindings do not cover the return timing requirement")


def legacy_delivery_bindings() -> DeliveryBindings:
    return DeliveryBindings(delivery_relationship=DELIVERY_RELATIONSHIP, delivery_time=DELIVERY_TIME)


def read_delivery_bindings(source_dir: Path) -> DeliveryBindings:
    try:
        payload = (source_dir / "bindings.json").read_bytes()
    except FileNotFoundError:
        return legacy_delivery_bindings()
    return DeliveryBindings.model_validate_json(payload)


def delivery_binding_issues(bindings: DeliveryBindings) -> list[DeliveryBindingIssue]:
    issues = []
    if bindings.delivery_relationship != DELIVERY_RELATIONSHIP:
        issues.append(DeliveryBindingIssue(
            id="delivery_relationship",
            code="delivery_relationship_unbound",
            message_en="Order line to delivery event relationship is not bound",
            message_zh="订单明细到签收事件的关联未绑定",
        ))
    if bindings.delivery_time != DELIVERY_TIME:
        issues.append(DeliveryBindingIssue(
            id="delivery_time",
            code="delivery_time_unbound",
            message_en="Delivery time is not bound",
            message_zh="签收时间未绑定",
        ))
    return issues
