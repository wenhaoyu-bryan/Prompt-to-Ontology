#!/usr/bin/env python3
"""Derive the sample's return decisions from its source fixtures and check the gold."""

import csv
import json
import re
import sys
from datetime import datetime, timedelta
from pathlib import Path


DATA_DIR = Path(__file__).resolve().parent
UTC_TIMESTAMP = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?Z")
DAY = timedelta(days=1)


def read_csv(filename, key, *fields):
    with (DATA_DIR / filename).open(encoding="utf-8", newline="") as stream:
        reader = csv.DictReader(stream, strict=True)
        if reader.fieldnames != [key, *fields]:
            raise ValueError(f"{filename} requires columns {', '.join((key, *fields))}")
        rows = []
        for row in reader:
            if None in row or any(not value or not value.strip() for value in row.values()):
                raise ValueError(f"{filename} row {reader.line_num} has missing or extra fields")
            rows.append(row)
    return by_id(rows, key, filename)


def read_json(filename):
    with (DATA_DIR / filename).open(encoding="utf-8") as stream:
        result = json.load(stream)
    if not isinstance(result, dict):
        raise ValueError(f"{filename} must contain a JSON object")
    return result


def by_id(rows, field, source):
    result = {}
    for row in rows:
        identifier = row.get(field) if isinstance(row, dict) else None
        if not isinstance(identifier, str) or not identifier.strip():
            raise ValueError(f"{source} contains a missing or invalid {field}")
        if identifier in result:
            raise ValueError(f"{source} contains duplicate {field} {identifier}")
        result[identifier] = row
    return result


def json_records(document, field, key, source):
    records = document.get(field)
    if not isinstance(records, list) or not records:
        raise ValueError(f"{source} requires a nonempty {field} list")
    return by_id(records, key, source)


def timestamp(value, context):
    if isinstance(value, str) and UTC_TIMESTAMP.fullmatch(value):
        try:
            return datetime.fromisoformat(value[:-1] + "+00:00")
        except ValueError:
            pass
    raise ValueError(f"{context} requires a UTC timestamp ending in Z, got {value!r}")


def load_policies():
    document = read_json("policies.json")
    if (
        document.get("timezone") != "UTC"
        or document.get("policy_selected_by") != "ordered_at"
        or document.get("window_start_event") != "delivered"
        or document.get("deadline_inclusive") is not True
    ):
        raise ValueError("policies.json has invalid return-policy settings")
    versions = json_records(document, "versions", "policy_id", "policies.json")
    effective_policies = {}
    for policy_id, policy in versions.items():
        effective_from = timestamp(policy.get("effective_from"), f"{policy_id} effective_from")
        if effective_from in effective_policies:
            raise ValueError(f"{policy_id} shares an effective_from timestamp with another policy")
        days = policy.get("return_window_days")
        if type(days) is not int or days < 0 or policy.get("final_sale_excluded") is not True:
            raise ValueError(f"{policy_id} requires a nonnegative window and final-sale exclusion")
        effective_policies[effective_from] = policy
    return sorted(effective_policies.items(), reverse=True)


def load_deliveries(lines, orders):
    events = read_csv(
        "fulfillment_events.csv", "event_id", "order_line_id", "event_type", "event_at"
    )
    shipments = []
    deliveries = {}
    for event_id, event in events.items():
        line_id = event["order_line_id"]
        if line_id not in lines:
            raise ValueError(f"{event_id} refers to unknown order line {line_id}")
        occurred_at = timestamp(event["event_at"], f"{event_id} event_at")
        if occurred_at < orders[lines[line_id]["order_id"]]:
            raise ValueError(f"{event_id} occurs before its order")
        event_type = event["event_type"]
        if event_type == "shipped":
            shipments.append((line_id, event_id, occurred_at))
        elif event_type == "delivered":
            if line_id in deliveries:
                raise ValueError(f"{line_id} has multiple delivered events")
            deliveries[line_id] = (event_id, occurred_at)
        else:
            raise ValueError(f"{event_id} has unknown event type {event_type}")
    for line_id, shipment_id, shipped_at in shipments:
        if line_id in deliveries and shipped_at > deliveries[line_id][1]:
            raise ValueError(f"{shipment_id} occurs after delivery for {line_id}")
    return deliveries


def derive_answers():
    orders = {
        order_id: timestamp(order["ordered_at"], f"{order_id} ordered_at")
        for order_id, order in read_csv("orders.csv", "order_id", "ordered_at").items()
    }
    lines = read_csv(
        "order_lines.csv", "order_line_id", "order_id", "sku", "product_name", "final_sale_at_purchase"
    )
    for line_id, line in lines.items():
        if line["order_id"] not in orders:
            raise ValueError(f"{line_id} refers to unknown order {line['order_id']}")
        if line["final_sale_at_purchase"] not in {"true", "false"}:
            raise ValueError(f"{line_id} final_sale_at_purchase must be true or false")

    deliveries = load_deliveries(lines, orders)
    policies = load_policies()
    questions = json_records(read_json("questions.json"), "questions", "id", "questions.json")
    answers = {}
    for question_id, question in questions.items():
        requested_at = timestamp(question.get("requested_at"), f"{question_id} requested_at")
        line_ids = question.get("order_line_ids")
        if not isinstance(line_ids, list) or not line_ids:
            raise ValueError(f"{question_id} requires a nonempty order_line_ids list")
        seen = set()
        answer_lines = []
        for line_id in line_ids:
            if not isinstance(line_id, str) or line_id not in lines:
                raise ValueError(f"{question_id} refers to unknown order line {line_id!r}")
            if line_id in seen:
                raise ValueError(f"{question_id} repeats order line {line_id}")
            seen.add(line_id)
            line = lines[line_id]
            order_id = line["order_id"]
            purchased_at = orders[order_id]
            if requested_at < purchased_at:
                raise ValueError(f"{question_id} requests a return before order {order_id}")
            policy = next((version for effective, version in policies if effective <= purchased_at), None)
            if policy is None:
                raise ValueError(f"{order_id} predates every policy version")
            answer_lines.append(decide(line, policy, deliveries.get(line_id), requested_at))
        answers[question_id] = {"id": question_id, "lines": answer_lines}
    return answers


def decide(line, policy, delivery, requested_at):
    window = policy["return_window_days"]
    deadline_at = elapsed_days = delivery_id = None
    if delivery is not None:
        delivery_id, delivered_at = delivery
        deadline_at = delivered_at + timedelta(days=window)
        elapsed = requested_at - delivered_at
        elapsed_days = elapsed / DAY if elapsed.seconds or elapsed.microseconds else elapsed.days

    if line["final_sale_at_purchase"] == "true":
        status, reason = "ineligible", "final_sale"
    elif delivery is None:
        status, reason = "unknown", "missing_delivery"
    elif requested_at < delivered_at:
        status, reason = "ineligible", "before_delivery"
    elif requested_at <= deadline_at:
        status, reason = "eligible", "within_window"
    else:
        status, reason = "ineligible", "outside_window"

    line_id = line["order_line_id"]
    policy_id = policy["policy_id"]
    return {
        "order_line_id": line_id,
        "status": status,
        "reason_code": reason,
        "policy_id": policy_id,
        "return_window_days": window,
        "elapsed_days": elapsed_days,
        "deadline_at": deadline_at.isoformat().replace("+00:00", "Z") if deadline_at else None,
        "evidence": {
            "order_id": line["order_id"],
            "order_line_id": line_id,
            "delivery_event_id": delivery_id,
            "policy_id": policy_id,
        },
        "missing_evidence": ["delivered_event"] if delivery is None else [],
    }


def verify_bindings():
    try:
        bindings = read_json("bindings.json")
    except FileNotFoundError:
        # Older datasets imply the standard CSV bindings when the file is absent.
        return
    if bindings.get("delivery_relationship") != {
        "source_key": "order_lines.csv.order_line_id",
        "target_key": "fulfillment_events.csv.order_line_id",
        "event_type": "delivered",
    }:
        raise ValueError("delivery_relationship_unbound: order lines must be bound to delivery events")
    if bindings.get("delivery_time") != "fulfillment_events.csv.event_at":
        raise ValueError("delivery_time_unbound: delivery time is not bound")
    if bindings.keys() - {"delivery_relationship", "delivery_time"}:
        raise ValueError("bindings.json contains unsupported fields")


def verify():
    verify_bindings()
    answers = derive_answers()
    gold = json_records(read_json("gold.json"), "answers", "id", "gold.json")
    if answers.keys() != gold.keys():
        raise ValueError(
            f"gold.json answer IDs differ. Missing {sorted(answers.keys() - gold.keys())!r}. "
            f"Unexpected {sorted(gold.keys() - answers.keys())!r}."
        )
    line_count = 0
    errors = []
    for question_id, answer in answers.items():
        for line in answer["lines"]:
            order_id = line["evidence"]["order_id"]
            delivery_id = line["evidence"]["delivery_event_id"] or "missing"
            print(
                f"{question_id} {line['order_line_id']} {line['status']} ({line['reason_code']}) "
                f"order={order_id} delivery={delivery_id} policy={line['policy_id']} "
                f"window_days={line['return_window_days']} elapsed_days={line['elapsed_days']} "
                f"deadline={line['deadline_at']}"
            )
            line_count += 1
        expected = json.dumps(gold[question_id], ensure_ascii=False, sort_keys=True)
        actual = json.dumps(answer, ensure_ascii=False, sort_keys=True)
        if actual != expected:
            errors.append(f"Gold differs for {question_id}\n  Expected {expected}\n  Derived  {actual}")
    if errors:
        raise ValueError("\n".join(errors))
    print(f"Verified {len(answers)} questions and {line_count} order-line decisions.")


if __name__ == "__main__":
    try:
        verify()
    except (OSError, ValueError, OverflowError, csv.Error) as error:
        print(f"Verification failed. {error}", file=sys.stderr)
        sys.exit(1)
