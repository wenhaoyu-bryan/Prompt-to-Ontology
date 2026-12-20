"""Business bindings for the return package and the standalone returns database."""

from retail_returns.service import describe_ontology

from .projection import fact, key, link, link_type, trace


TYPE_NAMES = dict(Order="订单", OrderLine="订单明细", FulfillmentEvent="履约事件", PolicyVersion="政策版本")


def package_graph(package, decision):
    return project(package.snapshot, decision)


def project(snapshot, decision):
    model = describe_ontology(snapshot)
    definitions, nodes, edges = [], [], []
    for obj in model.types:
        properties = [{**field.model_dump(), "required": True, "source": field.name} for field in obj.fields]
        definitions.append(dict(name=obj.name, id_field=obj.id_field, source=obj.source_file, properties=properties))
        for row in obj.records:
            identifier = row[obj.id_field]
            nodes.append(fact(obj.name, identifier, row, [dict(source=obj.source_file, locator=identifier)],
                              type_zh=TYPE_NAMES.get(obj.name),
                              label_zh={"shipped": "已发货", "delivered": "已签收"}.get(row.get("event_type")),
                              label=row.get("product_name") or row.get("event_type"),
                              subtitle=row.get("sku") or row.get("event_at") or row.get("ordered_at")))
    types = [
        link_type("contains", "Order", "OrderLine", "ONE_TO_MANY", join="Order.order_id = OrderLine.order_id",
                  foreign_key="order_id"),
        link_type("event", "OrderLine", "FulfillmentEvent", "ONE_TO_MANY",
                  join="OrderLine.order_line_id = FulfillmentEvent.order_line_id", foreign_key="order_line_id"),
        link_type("policy", "Order", "PolicyVersion", "MANY_TO_ONE", derived=True,
                  join="max(effective_from | effective_from ≤ ordered_at)"),
    ]
    for line in snapshot.dataset.order_lines.values():
        edges.append(link("contains", key("Order", line.order_id), key("OrderLine", line.order_line_id), label_zh="包含"))
    for event in snapshot.dataset.events.values():
        edges.append(link("event", key("OrderLine", event.order_line_id), key("FulfillmentEvent", event.event_id),
                          label={"shipped": "Shipment event", "delivered": "Delivery event"}.get(event.event_type, event.event_type),
                          label_zh={"shipped": "发货", "delivered": "签收"}.get(event.event_type)))
    for order, policy in model.policy_at_purchase.items():
        edges.append(link("policy", key("Order", order), key("PolicyVersion", policy), identity=key("policy", order), label_zh="适用政策"))
    return dict(schema=dict(object_types=definitions, link_types=types), nodes=nodes, links=edges,
                decision=decision_trace(decision) if decision else None)


def decision_trace(row):
    line = key("OrderLine", row.order_line_id)
    policy = [key("Order", row.order_id), key("PolicyVersion", row.policy.policy_id)]
    delivery = [key("FulfillmentEvent", row.evidence.delivery.record_id)] if row.evidence.delivery else []
    sources = dict(sku=[line], policy_id=policy, return_window_days=policy,
                   elapsed_days=delivery, final_sale_at_purchase=[line])
    values = {
        "returnable_item": (dict(final_sale_at_purchase=row.final_sale_at_purchase,
                                 final_sale_excluded=row.policy.final_sale_excluded), [line, *policy]),
        "delivery_event": (dict(delivered_at=row.delivered_at), delivery),
        "delivered_by_request": (dict(delivered_at=row.delivered_at, requested_at=row.requested_at), delivery),
        "return_window": (dict(elapsed_days=row.elapsed_days, return_window_days=row.policy.return_window_days,
                               deadline_at=row.deadline_at), [*delivery, *policy]),
    }
    return trace(row, "OrderLine", values.__getitem__, sources)
