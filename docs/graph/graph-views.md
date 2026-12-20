# Three views for graph review

[简体中文](graph-views.zh-CN.md) · Read-only graph views

**The same request cites the same four records. Why did it change from eligible to ineligible?** Start with the check, follow the delivery back to its order line and inspect how the model defines a delivery. Keep all three views in the same workspace.

This study builds on the product at `970740b`. The screenshots show a separate prototype using the [public returns sample](../../sample-data/retail-returns/) and captured CLI output. The additional requirement and the project records come from development revision `340ee70`. [Open the live views](../shared-workspaces.md#browse-graph-views) to inspect the data in your own CLI workspace. The screenshots below preserve the original design study.

| Entry point | Open first | Review question |
| --- | --- | --- |
| Definition or source mapping | Model | Which fields identify the object, and what connects its type to others? |
| Business record | Relationships | Which records are adjacent, and what supports each link? |
| A CLI or agent result | Decision trace, list first | What decided the outcome, what is missing, or what changed? |

## 1. Model

![Types, fields and constraints for orders, lines, fulfillment events and policies](../../media/graph-views/model-graph.png)

Show names, keys, core fields and cardinality on ER-style nodes and edges. Keep longer constraints and field mappings in the inspector. Select Order line and open the mapping details to see source fields, target properties and non-null sample counts. Open the instances to check one record in context.

- **Solid links** show declared associations. An order line references its order through `order_id`. PK and FK describe identity and reference constraints in the sample. The CSV files do not enforce database constraints.
- **Dashed links** show conditional matches. Select the latest policy with `effective_from ≤ ordered_at`. The delivery time starts the clock.
- **Across services**, allow one object to draw from several tables. Retain the service, table, join fields and business key. Treat identical column names as candidates for review. Distinguish a missing key, an unmapped property and a mapped property with no sample value.

A count of 5/5 means all five sample lines have a value. Inspect a record before concluding that a mapping is correct.

## 2. Relationships

![One hop from LINE-A shows the order, shipment and delivery](../../media/graph-views/object-graph.png)

Start with the focus object and one hop. Show a readable name, identifier and useful property on each card. Inspect a node for the source record or an edge for direction and join conditions. Expand one neighbor group, change focus or reset to one hop. Keep the full graph available for orientation.

![The expanded order reaches its policy. The selected shipment is related but uncited.](../../media/graph-views/cited.png)

The first hop around `LINE-A` includes the order, shipment and delivery. Only three of four cited records are visible because the policy is reached through the order. Expanding the order shows five objects and all four citations. The check uses delivery `EV-A-DEL` to start the window. Shipment `EV-A-SHIP` provides context.

[Semantica Explorer](https://github.com/semantica-agi/semantica/blob/main/docs/reference/explorer.md) provides a reference for neighborhood expansion, filters and path finding. Mark a record as cited only when the check references it. Proximity, a shortest path and semantic similarity provide no such guarantee.

## 3. Decision trace

![The default list leads with the change, observed values and failed requirement](../../media/graph-views/decision-list.png)

**Read the list first.** Show the outcome and a verifiable reason. Select the condition that changed the outcome or the first missing input. Show scope, observed value, requirement and outcome. The inspector exposes source locations, record or rule IDs, request time and versions. Report only checks supported by the result. Preserve distinctions between passed, failed, out of scope, missing evidence and an unavailable execution record.

**Open paths when conditions branch.** Show inputs, checks and outcomes for the same decision. Draw shared inputs once and connect an additional requirement only to the result that used it. Arrows express dependencies. They do not imply execution order. Both views link back to the underlying objects.

![Shared inputs and the additional rule in the comparison snapshot](../../media/graph-views/decision-graph.png)

| Review case | Evidence | Interpretation |
| --- | --- | --- |
| `LINE-A`, Dec 10 at 12:00 UTC | Policy `RET-01` applies at purchase. Delivery was Nov 16. At day 24 the line meets the 30-day window. The comparison adds `lamp_limit` for `LT-001`, with a 21-day maximum. | The extra rule fails by 3 days. The base deadline stays Dec 16 at 12:00 UTC. Comparing snapshots does not activate a policy. |
| `LINE-B`, Dec 6 at 12:00 UTC | Delivery `EV-B-DEL` places the request at day 20. Policy `RET-02` allows 14 days. | The request is 6 days late. The list alone explains it. |
| `LINE-C`, same time | Shipment is present. A missing `delivery_event` leaves the deadline unknown. | Report `unknown`. Open the fulfillment records to investigate the gap. |

Dates are in 2026. Original snapshot `c61110b3` and comparison `a34246c4` use evaluator `retail-returns-v1`. The added rule digest also changes the mapping version. Short identifiers should expand to their full values.

## Cross-domain check

![Project ownership is supported by a dated link and a source line](../../media/graph-views/project.png)

Project records contain five types, four link types, six records and four links. Select the ownership edge to inspect the `since` property and line 4 of `brief.md`. A kickoff attendee has no ownership edge. This workspace has no configured decision. Retain model and relationship browsing. Keep that state distinct from a record without a check and an executed check missing evidence.

## Review criteria

1. Keep workspace, capability, subject, request time, snapshot, mapping and evaluator together. Compare the same question, subject and time. Identify changed records, requirements and versions separately when several inputs differ.
2. Inspect a type, open an instance and trace a link to its source. Returning to the result preserves the check. Changing workspaces clears the prior selection.
3. Explain the late request and missing delivery without opening the path diagram. Show why the additional rule affects only the comparison for A. Review performs no writes.
4. If the original snapshot or evaluator is unavailable, say so. Offer an explicit, separate current lookup. On small screens provide ordered fields, records and evidence with an optional canvas.

The [current CLI constraints on links and historical checks](../cli.md) still apply. This study uses fixed examples. It does not test arbitrary workspace deep links, automated ER extraction, causal attribution across simultaneous changes or large-graph performance.
