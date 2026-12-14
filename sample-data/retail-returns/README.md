# Same lamp, same delivery, different return decisions

[简体中文](README.zh-CN.md) · [Install and test this package in a local workspace](../../docs/cli.md#install-a-workspace)

Two customers bought the same **Arc Desk Lamp** (`LT-001`) from the fictional retailer **Northline Home**. Both lamps arrived on November 16 at 12:00 UTC. Both customers requested a return on December 6 at 12:00 UTC, exactly 20 days later. Can both lamps be returned?

| Order | Purchased (UTC) | Policy at purchase | Deadline (UTC) | Decision |
| --- | --- | --- | --- | --- |
| `ORD-A` | Nov 1, 09:00 | `RET-01` · 30 days | Dec 16, 12:00 | **Eligible** |
| `ORD-B` | Nov 11, 09:00 | `RET-02` · 14 days | Nov 30, 12:00 | **Ineligible · window expired** |

Northline Home shortened its return window on November 8, 2026. The order timestamp determines which policy applies. The delivery timestamp for each line determines when its return window begins.

## Run the demo

Start Prompt-to-Ontology and open **Retail returns**. Its backend imports the three CSVs and [policies.json](policies.json) into a local runtime snapshot and computes both decisions on request. Open an order's evidence to see the source record and field for its purchase, delivery, policy version, and the calculated deadline. The case requests use [questions.json](questions.json) for their line IDs and request times. [Quick start](../../README.md#quick-start)

For your own store, [import only the three CSVs and policies.json](../../docs/retail-returns-mcp.md#use-your-own-orders). Open `/returns` to check an order line using the actual request time. The bundled questions, rule explanations and verifier are optional.

## Two more scenarios

The same request timestamp, `2026-12-06T12:00:00Z`, applies to all four orders.

| Order | What the source records show | Expected decision |
| --- | --- | --- |
| `ORD-C` | The lamp shipped, and the source has no delivery record for it | `LINE-C` is unknown under `RET-02` because the deadline cannot be calculated. |
| `ORD-D` | A lamp and a final-sale Spare Shade (`SH-001`) both arrived eight days before the request | Under `RET-02`, `LINE-D1` is eligible through December 12 at 12:00 UTC. `LINE-D2` is ineligible because it was final sale at purchase. |

## Draft the schema

1. In Prompt-to-Ontology, open **Data Pipeline → Design schema draft**. Upload the three source CSVs together.

   | CSV | Records and keys |
   | --- | --- |
   | [orders.csv](orders.csv) | One purchase per `order_id`, with `ordered_at`. |
   | [order_lines.csv](order_lines.csv) | One purchased item per `order_line_id`, linked by `order_id`, with its SKU, product name, and final-sale status at purchase. |
   | [fulfillment_events.csv](fulfillment_events.csv) | One event per `event_id`, linked by `order_line_id`, with its type and timestamp. |

2. Review the proposed paths from `Order` to `OrderLine` to `FulfillmentEvent`. In the reference model, each line records the purchased SKU and each order selects the latest policy version effective at `ordered_at`.
3. Use the three CSVs for this draft exercise. The app's Retail Returns demo imports its bundled dataset independently of drafts. The Pet Food workspace uses its own graph runtime. [Assisted build and schema design](https://github.com/wenhaoyu-bryan/Prompt-to-Ontology/blob/main/docs/assisted-build.md)

## Verify the decisions

From the dataset directory, run the standalone verifier with Python 3. It uses the standard library and runs independently of the application and MCP.

```sh
python3 verify.py
```

From the repository root, the equivalent command is `python3 sample-data/retail-returns/verify.py`.

The verifier reads questions, source records, and policy versions, then checks its line-level decisions, policy IDs, and source locators against the separate expected results in `gold.json`. For this fictional store, the window runs from recorded delivery through the exact UTC deadline, inclusive. A final-sale item is ineligible and a shipment event cannot establish delivery.

The store, records, and policy dates are synthetic. Shopify's documentation on order-time rules and final-sale exceptions inspired the example. [Shopify Help Center](https://help.shopify.com/en/manual/fulfillment/managing-orders/returns/return-rules)
