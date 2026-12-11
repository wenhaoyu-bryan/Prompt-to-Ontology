"""Exercise source bindings and acceptance through the real Retail Returns evaluator."""

import unittest

from retail_returns.build_inputs import BuildProposal, validate_build


DDL = """CREATE TABLE purchases (
    number TEXT PRIMARY KEY,
    purchased_at TIMESTAMPTZ
);
CREATE TABLE purchase_items (
    line_id TEXT PRIMARY KEY,
    parent_number TEXT REFERENCES purchases(number),
    item_sku TEXT,
    label TEXT,
    final_sale BOOLEAN
);
CREATE TABLE logistics_events (
    event_key TEXT PRIMARY KEY,
    line_ref TEXT REFERENCES purchase_items(line_id),
    status TEXT,
    event_ts TIMESTAMPTZ
);"""
POLICY_ONE = "Policy R-ONE gives 30 days from delivery."
POLICY_TWO = "Policy R-TWO gives 14 days from delivery from November 8."
ORDER_CSV = """number,purchased_at
PA,2026-11-01T09:00:00Z
PB,2026-11-11T09:00:00Z
PC,2026-11-11T09:00:00Z
"""
LINE_CSV = """line_id,parent_number,item_sku,label,final_sale
LA,PA,LAMP,Arc Desk Lamp,false
LB,PB,LAMP,Arc Desk Lamp,false
LC,PC,LAMP,Arc Desk Lamp,false
"""
EVENT_CSV = """event_key,line_ref,status,event_ts
EA,LA,delivered,2026-11-16T12:00:00Z
EB,LB,delivered,2026-11-16T12:00:00Z
EC,LC,shipped,2026-11-14T08:00:00Z
"""


def build_fixture():
    requested_at = "2026-12-06T12:00:00Z"
    sources = {
        "src-ddl": ("purchases.sql", DDL.encode()),
        "src-sop": ("policy.md", f"# Shop policy\n{POLICY_ONE}\n\n{POLICY_TWO}\n".encode()),
        "src-orders": ("purchases.csv", ORDER_CSV.encode()),
        "src-lines": ("items.csv", LINE_CSV.encode()),
        "src-events": ("tracking.csv", EVENT_CSV.encode()),
    }
    proposal = {
        "shop": "Synthetic shop",
        "files": {
            "ddl": "src-ddl", "sop": "src-sop", "orders": "src-orders",
            "order_lines": "src-lines", "fulfillment_events": "src-events",
        },
        "tables": {
            "orders": "purchases", "order_lines": "purchase_items",
            "fulfillment_events": "logistics_events",
        },
        "mappings": {
            "orders": {"order_id": "number", "ordered_at": "purchased_at"},
            "order_lines": {
                "order_line_id": "line_id", "order_id": "parent_number", "sku": "item_sku",
                "product_name": "label", "final_sale_at_purchase": "final_sale",
            },
            "fulfillment_events": {
                "event_id": "event_key", "order_line_id": "line_ref", "event_type": "status", "event_at": "event_ts",
            },
        },
        "policies": [
            {
                "policy_id": "R-ONE", "effective_from": "2026-09-01T00:00:00Z",
                "return_window_days": 30, "final_sale_excluded": True,
            },
            {
                "policy_id": "R-TWO", "effective_from": "2026-11-08T00:00:00Z",
                "return_window_days": 14, "final_sale_excluded": True,
            },
        ],
        "policy_evidence": {"R-ONE": POLICY_ONE, "R-TWO": POLICY_TWO},
        "acceptance": [
            {
                "id": "AC-A", "order_line_id": "LA", "requested_at": requested_at,
                "expected_status": "eligible", "expected_reason_code": "within_window",
            },
            {
                "id": "AC-B", "order_line_id": "LB", "requested_at": requested_at,
                "expected_status": "ineligible", "expected_reason_code": "outside_window",
            },
            {
                "id": "AC-C", "order_line_id": "LC", "requested_at": requested_at,
                "expected_status": "unknown", "expected_reason_code": "missing_delivery",
            },
        ],
    }
    return proposal, sources


class RetailBuildInputTests(unittest.TestCase):
    def setUp(self):
        self.proposal, self.sources = build_fixture()

    def validate(self):
        return validate_build(BuildProposal.model_validate(self.proposal), self.sources)

    def test_renamed_sources_build_verified_dataset_and_lineage(self):
        result = self.validate()

        self.assertEqual(result.issues, [])
        self.assertIsNotNone(result.dataset)
        self.assertEqual(result.dataset.events["EB"].event_at.isoformat(), "2026-11-16T12:00:00+00:00")
        self.assertEqual(result.dataset.comparison[0].order_line_ids, ("LA",))
        self.assertEqual(result.dataset.comparison[1].order_line_ids, ("LB",))
        self.assertEqual(len(result.definitions["objects"]), 3)
        self.assertEqual(len(result.definitions["relationships"]), 2)
        self.assertEqual(result.policy_sources["R-TWO"]["start_line"], 4)
        self.assertEqual(result.policy_sources["R-TWO"]["file"], "policy.md")
        self.assertEqual([case["actual_status"] for case in result.cases], ["eligible", "ineligible", "unknown"])
        self.assertTrue(all(case["passed"] for case in result.cases))

    def test_missing_mapping_is_not_an_unknown_decision(self):
        del self.proposal["mappings"]["fulfillment_events"]["event_at"]

        result = self.validate()

        self.assertIsNone(result.dataset)
        self.assertEqual(result.cases, [])
        self.assertIn("delivery_time_unbound", [issue["code"] for issue in result.issues])

    def test_ddl_foreign_key_has_to_match_the_proposed_relationship(self):
        self.sources["src-ddl"] = (
            "purchases.sql", DDL.replace("REFERENCES purchase_items(line_id)", "REFERENCES purchases(number)").encode()
        )

        result = self.validate()

        self.assertIsNone(result.dataset)
        self.assertIn("delivery_relationship_unbound", [issue["code"] for issue in result.issues])

    def test_sop_excerpt_must_be_verbatim(self):
        self.proposal["policy_evidence"]["R-TWO"] = "The policy gives 21 days."

        result = self.validate()

        self.assertIsNone(result.dataset)
        self.assertNotIn("R-TWO", result.policy_sources)
        self.assertIn("invalid_policy_citation", [issue["code"] for issue in result.issues])

    def test_policy_change_needs_updated_acceptance_expectations(self):
        self.proposal["policies"][1]["return_window_days"] = 21

        result = self.validate()

        self.assertIsNone(result.dataset)
        self.assertIn("acceptance_failed", [issue["code"] for issue in result.issues])
        self.assertEqual(result.cases[1]["actual_status"], "eligible")
        self.assertEqual(result.cases[2]["actual_status"], "unknown")

    def test_unsafe_deadline_is_rejected_before_evaluation(self):
        self.proposal["policies"][1]["return_window_days"] = 10**14

        result = self.validate()

        self.assertIsNone(result.dataset)
        self.assertEqual(result.issues[0]["code"], "invalid_dataset")
        self.assertIn("exceeds the supported date range", result.issues[0]["message"])

    def test_invalid_csv_binding_is_blocked_before_evaluation(self):
        self.sources["src-events"] = ("tracking.csv", EVENT_CSV.replace("event_ts", "datetime").encode())

        result = self.validate()

        self.assertIsNone(result.dataset)
        self.assertEqual(result.issues[0]["code"], "delivery_time_unbound")

    def test_missing_delivery_acceptance_must_be_exercised(self):
        self.proposal["acceptance"].pop()

        result = self.validate()

        self.assertIsNone(result.dataset)
        self.assertEqual(result.issues[0]["code"], "missing_delivery_case_required")


if __name__ == "__main__":
    unittest.main()
