"""Exercise the read-only demo against imported data, without Neo4j."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime, timedelta
from hashlib import sha256
import json
from pathlib import Path
import shutil
import sqlite3
from tempfile import TemporaryDirectory
from threading import Barrier
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from fastapi import FastAPI
from fastapi.testclient import TestClient

from retail_returns import api
from retail_returns.service import (
    EVALUATION_VERSION,
    MAPPING_VERSION,
    RetailReturnsService,
    build_snapshot,
    evaluate,
    read_dataset,
)


FIXTURE = Path(__file__).resolve().parents[2] / "sample-data" / "retail-returns"
URL = "/api/retail-returns/comparison"
ELIGIBILITY_URL = "/api/retail-returns/eligibility"
ONTOLOGY_URL = "/api/retail-returns/ontology"
REQUESTED_AT = "2026-12-06T12:00:00Z"


class RetailReturnsTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        self.sources = root / "source"
        self.sources.mkdir()
        for name in ("orders.csv", "order_lines.csv", "fulfillment_events.csv", "policies.json", "questions.json"):
            shutil.copyfile(FIXTURE / name, self.sources / name)
        self.snapshot = root / "runtime" / "dataset.sqlite3"
        self.legacy = self.snapshot.with_suffix(".json")
        self.service = RetailReturnsService(self.sources, self.snapshot)
        patcher = patch.object(api, "service", self.service)
        patcher.start()
        self.addCleanup(patcher.stop)
        app = FastAPI()
        app.include_router(api.router)
        self.client = TestClient(app)
        self.addCleanup(self.client.close)

    def comparison(self):
        response = self.client.get(URL)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def eligibility(self, order_line_id, requested_at=REQUESTED_AT, **replay):
        return self.client.get(
            ELIGIBILITY_URL,
            params={"order_line_id": order_line_id, "requested_at": requested_at, **replay},
        )

    def test_compares_actual_lines_and_preserves_source_evidence(self):
        self.assertFalse(self.snapshot.exists())
        comparison = self.comparison()
        self.assertTrue(self.snapshot.exists())
        self.assertEqual(comparison["mapping_version"], MAPPING_VERSION)
        self.assertEqual(comparison["evaluation_version"], EVALUATION_VERSION)
        first, second = comparison["cases"]
        self.assertEqual(first["snapshot_id"], comparison["snapshot_id"])
        self.assertEqual(second["snapshot_id"], comparison["snapshot_id"])
        self.assertEqual(comparison["store"], "Northline Home")
        self.assertEqual(comparison["requested_at"], "2026-12-06T12:00:00Z")
        self.assertEqual(first["sku"], second["sku"])
        self.assertEqual(first["delivered_at"], second["delivered_at"])
        self.assertEqual([item["order_id"] for item in (first, second)], ["ORD-A", "ORD-B"])
        self.assertEqual([item["status"] for item in (first, second)], ["eligible", "ineligible"])
        self.assertEqual(first["reason_code"], "within_window")
        self.assertEqual(second["reason_code"], "outside_window")
        self.assertEqual(first["deadline_at"], "2026-12-16T12:00:00Z")
        self.assertEqual(second["deadline_at"], "2026-11-30T12:00:00Z")
        self.assertEqual(first["policy"]["policy_id"], "RET-01")
        self.assertEqual(second["policy"]["policy_id"], "RET-02")
        self.assertEqual(second["evidence"], {
            "order": {"file": "orders.csv", "record_id": "ORD-B"},
            "order_line": {"file": "order_lines.csv", "record_id": "LINE-B"},
            "delivery": {"file": "fulfillment_events.csv", "record_id": "EV-B-DEL"},
            "policy": {"file": "policies.json", "record_id": "RET-02"},
        })
        shutil.rmtree(self.sources)
        self.assertEqual(self.comparison(), comparison)

    def test_ontology_lists_all_records_from_the_active_snapshot(self):
        response = self.client.get(ONTOLOGY_URL)
        self.assertEqual(response.status_code, 200, response.text)
        ontology = response.json()
        comparison = self.comparison()
        self.assertEqual(ontology["snapshot_id"], comparison["snapshot_id"])
        for case in comparison["cases"]:
            self.assertEqual(ontology["policy_at_purchase"][case["order_id"]], case["policy"]["policy_id"])
        self.assertEqual(ontology["mapping_version"], MAPPING_VERSION)
        mapped_types = {item["name"]: item for item in ontology["types"]}
        self.assertEqual(set(mapped_types), {"Order", "OrderLine", "FulfillmentEvent", "PolicyVersion"})
        self.assertEqual(mapped_types["Order"]["source_file"], "orders.csv")
        self.assertEqual(mapped_types["Order"]["id_field"], "order_id")
        self.assertEqual(mapped_types["Order"]["fields"], [
            {"name": "order_id", "type": "string"}, {"name": "ordered_at", "type": "datetime"},
        ])
        self.assertIn("LINE-C", {row["order_line_id"] for row in mapped_types["OrderLine"]["records"]})
        self.assertIn("shipped", {row["event_type"] for row in mapped_types["FulfillmentEvent"]["records"]})
        self.assertEqual(mapped_types["PolicyVersion"]["records"][1]["return_window_days"], 14)

        policies_path = self.sources / "policies.json"
        policies = json.loads(policies_path.read_text())
        policies["versions"][1]["return_window_days"] = 21
        policies_path.write_text(json.dumps(policies))
        self.assertEqual(self.client.get(ONTOLOGY_URL).json(), ontology)
        self.service.import_dataset(self.sources)
        updated = self.client.get(ONTOLOGY_URL).json()
        self.assertNotEqual(updated["snapshot_id"], ontology["snapshot_id"])
        self.assertEqual(updated["types"][3]["records"][1]["return_window_days"], 21)

    def test_workspace_selection_resolves_only_related_lines(self):
        for kind, record, expected in [
            ("OrderLine", "LINE-C", ["LINE-C"]),
            ("FulfillmentEvent", "EV-C-SHIP", ["LINE-C"]),
            ("Order", "ORD-D", ["LINE-D1", "LINE-D2"]),
            ("PolicyVersion", "RET-01", ["LINE-A"]),
        ]:
            with self.subTest(record=record):
                response = self.client.get(URL, params={"node_type": kind, "node": record})
                self.assertEqual(response.status_code, 200, response.text)
                cases = response.json()["cases"]
                self.assertEqual([case["order_line_id"] for case in cases], expected)
                for case in cases:
                    self.assertEqual(case, self.eligibility(case["order_line_id"]).json())

    def test_unknown_or_incomplete_selection_never_shows_the_default_pair(self):
        for params, status in [
            ({"node": "GONE", "node_type": "OrderLine"}, 404),
            ({"node": "LINE-C", "node_type": "Order"}, 404),
            ({"node_type": "OrderLine"}, 422),
            ({"node": "LINE-C", "node_type": "PetFoodProduct"}, 422),
        ]:
            with self.subTest(params=params):
                self.assertEqual(self.client.get(URL, params=params).status_code, status)

    def test_single_line_matches_comparison_and_links_to_same_request(self):
        for case in self.comparison()["cases"]:
            with self.subTest(line=case["order_line_id"]):
                response = self.eligibility(case["order_line_id"], "2026-12-06T12:00:00+00:00")
                self.assertEqual(response.status_code, 200, response.text)
                self.assertEqual(response.json(), case)
                self.assertEqual(case["missing_evidence"], [])
                location = urlsplit(case["web_path"])
                self.assertEqual(location.path, "/returns")
                self.assertEqual(parse_qs(location.query), {
                    "order_line_id": [case["order_line_id"]],
                    "requested_at": [REQUESTED_AT],
                    "snapshot_id": [case["snapshot_id"]],
                    "evaluation_version": [case["evaluation_version"]],
                })

    def test_single_line_distinguishes_missing_evidence_and_invalid_requests(self):
        response = self.eligibility("LINE-C")
        self.assertEqual(response.status_code, 200, response.text)
        result = response.json()
        self.assertEqual((result["status"], result["reason_code"]), ("unknown", "missing_delivery"))
        self.assertEqual(result["missing_evidence"], ["delivery_event"])
        self.assertIsNone(result["deadline_at"])
        self.assertIsNone(result["evidence"]["delivery"])
        self.assertEqual(self.eligibility("LINE-ABSENT").status_code, 404)
        self.assertEqual(self.eligibility("LINE-A", "2026-10-31T00:00:00Z").status_code, 422)
        self.assertEqual(self.eligibility("LINE-A", "2026-12-06T12:00:00").status_code, 422)
        self.assertEqual(self.eligibility("LINE-A", "2026-12-06T13:00:00+01:00").status_code, 422)

    def test_single_line_evaluates_an_order_absent_from_demo_questions(self):
        additions = {
            "orders.csv": "ORD-E,2026-11-19T09:00:00Z",
            "order_lines.csv": "LINE-E,ORD-E,LT-001,Arc Desk Lamp,false",
            "fulfillment_events.csv": "EV-E-DEL,LINE-E,delivered,2026-11-22T12:00:00Z",
        }
        for file, row in additions.items():
            with (self.sources / file).open("a", encoding="utf-8") as stream:
                stream.write(row + "\n")

        response = self.eligibility("LINE-E")
        self.assertEqual(response.status_code, 200, response.text)
        result = response.json()
        self.assertEqual((result["status"], result["reason_code"]), ("eligible", "within_window"))
        self.assertEqual(result["deadline_at"], REQUESTED_AT)
        self.assertEqual(result["policy"]["policy_id"], "RET-02")
        self.assertEqual(result["evidence"]["delivery"]["record_id"], "EV-E-DEL")

    def test_reimport_preserves_the_old_link_and_updates_the_active_snapshot(self):
        original = self.comparison()
        original_second = original["cases"][1]
        policy_file = self.sources / "policies.json"
        policies = json.loads(policy_file.read_text())
        policies["versions"][1]["return_window_days"] = 21
        policy_file.write_text(json.dumps(policies))
        order_file = self.sources / "orders.csv"
        order_file.write_text(
            order_file.read_text().replace("ORD-A,2026-11-01T09:00:00Z", "ORD-A,2026-11-08T00:00:00Z")
        )
        self.assertEqual(self.comparison(), original)
        self.service.import_dataset(self.sources)
        first, second = self.comparison()["cases"]
        self.assertEqual(first["policy"]["policy_id"], "RET-02")
        self.assertEqual(first["policy"]["effective_from"], first["ordered_at"])
        self.assertEqual(second["status"], "eligible")
        self.assertEqual(second["deadline_at"], "2026-12-07T12:00:00Z")
        self.assertNotEqual(second["snapshot_id"], original_second["snapshot_id"])

        restarted = RetailReturnsService(self.sources, self.snapshot)
        with patch.object(api, "service", restarted):
            original_query = urlsplit(original_second["web_path"]).query
            replay = self.client.get(f"{ELIGIBILITY_URL}?{original_query}")
            self.assertEqual(replay.status_code, 200, replay.text)
            self.assertEqual(replay.json(), original_second)
            self.assertEqual(self.eligibility("LINE-B").json(), second)

    def test_invalid_or_unavailable_replay_never_uses_the_current_snapshot(self):
        self.assertEqual(
            self.eligibility("LINE-B", snapshot_id="missing", evaluation_version=EVALUATION_VERSION).status_code,
            410,
        )
        self.assertFalse(self.snapshot.exists())
        current = self.eligibility("LINE-B").json()
        self.assertEqual(self.eligibility("LINE-B", snapshot_id=current["snapshot_id"]).status_code, 422)
        self.assertEqual(self.eligibility("LINE-B", evaluation_version=EVALUATION_VERSION).status_code, 422)
        unavailable = self.eligibility(
            "LINE-B", snapshot_id=current["snapshot_id"], evaluation_version="retail-returns-v0",
        )
        self.assertEqual(unavailable.status_code, 409)
        self.assertNotIn("status", unavailable.json())

    def test_legacy_snapshot_is_migrated_once_and_preserved_on_disk(self):
        legacy = read_dataset(self.sources)
        legacy.policies.versions[1].return_window_days = 21
        legacy_bytes = legacy.model_dump_json().encode("utf-8")
        self.legacy.parent.mkdir(parents=True)
        self.legacy.write_bytes(legacy_bytes)

        migrated = self.eligibility("LINE-B").json()
        self.assertEqual(migrated["status"], "eligible")
        self.assertEqual(migrated["snapshot_id"], build_snapshot(legacy).snapshot_id)
        self.assertEqual(self.legacy.read_bytes(), legacy_bytes)

        self.legacy.write_bytes(b"obsolete legacy file")
        with patch.object(api, "service", RetailReturnsService(self.sources, self.snapshot)):
            self.assertEqual(self.eligibility("LINE-B").json(), migrated)

    def test_first_explicit_import_retains_the_legacy_history_before_activation(self):
        legacy = read_dataset(self.sources)
        legacy.policies.versions[1].return_window_days = 21
        self.legacy.parent.mkdir(parents=True)
        self.legacy.write_text(legacy.model_dump_json(), encoding="utf-8")
        self.service.import_dataset(self.sources)
        self.assertEqual(self.eligibility("LINE-B").json()["status"], "ineligible")
        migrated = self.eligibility(
            "LINE-B", snapshot_id=build_snapshot(legacy).snapshot_id, evaluation_version=EVALUATION_VERSION,
        )
        self.assertEqual(migrated.status_code, 200, migrated.text)
        self.assertEqual(migrated.json()["status"], "eligible")

    def test_concurrent_boot_and_repeated_import_share_one_immutable_record(self):
        workers = 4
        ready = Barrier(workers)

        def start_service(_index):
            service = RetailReturnsService(self.sources, self.snapshot)
            ready.wait(timeout=5)
            current = service.load_snapshot()
            service.import_dataset(self.sources)
            return current.snapshot_id

        with ThreadPoolExecutor(max_workers=workers) as executor:
            ids = set(executor.map(start_service, range(workers)))
        with closing(sqlite3.connect(self.snapshot)) as connection:
            stored = connection.execute("SELECT snapshot_id FROM snapshots").fetchall()
        self.assertEqual(len(ids), 1)
        self.assertEqual(stored, [(next(iter(ids)),)])

    def test_invalid_legacy_or_sqlite_data_returns_503(self):
        self.legacy.parent.mkdir(parents=True)
        self.legacy.write_text("invalid legacy snapshot", encoding="utf-8")
        with self.assertLogs(api.logger, level="ERROR"):
            self.assertEqual(self.eligibility("LINE-B").status_code, 503)
        self.legacy.unlink()
        self.snapshot.write_bytes(b"invalid SQLite database")
        with self.assertLogs(api.logger, level="ERROR"):
            self.assertEqual(self.eligibility("LINE-B").status_code, 503)

    def test_evaluation_honors_exact_deadline_and_missing_or_final_sale_evidence(self):
        dataset = self.service.load()
        requested_at = datetime.fromisoformat(REQUESTED_AT)
        short_window = evaluate(dataset, "LINE-B", requested_at)
        deadline = short_window.deadline_at
        self.assertEqual(evaluate(dataset, "LINE-B", deadline).status, "eligible")
        self.assertEqual(evaluate(dataset, "LINE-B", deadline + timedelta(microseconds=1)).status, "ineligible")
        missing = evaluate(dataset, "LINE-C", requested_at)
        self.assertEqual((missing.status, missing.reason_code), ("unknown", "missing_delivery"))
        self.assertIsNone(missing.deadline_at)
        self.assertIsNone(missing.evidence.delivery)
        self.assertEqual(evaluate(dataset, "LINE-D1", requested_at).status, "eligible")
        self.assertEqual(evaluate(dataset, "LINE-D2", requested_at).reason_code, "final_sale")

    def test_invalid_import_leaves_the_existing_runtime_snapshot_intact(self):
        original = self.comparison()
        order_lines = self.sources / "order_lines.csv"
        order_lines.write_text(order_lines.read_text().replace("LINE-A,ORD-A", "LINE-A,ORD-ABSENT"))
        with self.assertRaisesRegex(ValueError, "Unknown order ORD-ABSENT"):
            self.service.import_dataset(self.sources)
        self.assertEqual(self.comparison(), original)

    def test_deadline_overflow_cannot_replace_the_active_snapshot(self):
        original = self.eligibility("LINE-B").json()
        policy_file = self.sources / "policies.json"
        policies = json.loads(policy_file.read_text())
        events_file = self.sources / "fulfillment_events.csv"
        events = events_file.read_text()
        late_delivery = events.replace(
            "EV-D2-DEL,LINE-D2,delivered,2026-11-28T12:00:00Z",
            "EV-D2-DEL,LINE-D2,delivered,9999-12-31T12:00:00Z",
        )

        for days, records, affected_line in ((10**9, events, "LINE-B"), (14, late_delivery, "LINE-D2")):
            with self.subTest(days=days, affected_line=affected_line):
                policies["versions"][1]["return_window_days"] = days
                policy_file.write_text(json.dumps(policies))
                events_file.write_text(records)
                with self.assertRaisesRegex(ValueError, f"Return deadline for {affected_line}.*date range"):
                    self.service.import_dataset(self.sources)

                current = self.eligibility("LINE-B")
                self.assertEqual(current.status_code, 200, current.text)
                self.assertEqual(current.json(), original)
                replay = self.client.get(f"{ELIGIBILITY_URL}?{urlsplit(original['web_path']).query}")
                self.assertEqual(replay.status_code, 200, replay.text)
                self.assertEqual(replay.json(), original)

    def test_no_questions_or_demo_record_ids_are_required_even_after_restart(self):
        (self.sources / "questions.json").unlink()
        for file, row in [
            ("orders.csv", "BUY-7,2026-11-19T09:00:00Z"),
            ("order_lines.csv", "ITEM-7,BUY-7,KT-7,Kettle,false"),
            ("fulfillment_events.csv", "SHIP-7,ITEM-7,shipped,2026-11-21T09:00:00Z"),
        ]:
            path = self.sources / file
            path.write_text(path.read_text().splitlines()[0] + "\n" + row + "\n")
        self.service.import_dataset(self.sources)
        shutil.rmtree(self.sources)
        with patch.object(api, "service", RetailReturnsService(FIXTURE, self.snapshot)):
            case = self.eligibility("ITEM-7").json()
            self.assertEqual((case["status"], case["reason_code"]), ("unknown", "missing_delivery"))
            self.assertEqual(self.comparison()["cases"], [])
            self.assertIsNone(self.comparison()["requested_at"])
            selected = self.client.get(URL, params={
                "node_type": "FulfillmentEvent", "node": "SHIP-7", "requested_at": REQUESTED_AT,
            })
            self.assertEqual(selected.json()["cases"], [case])
            self.assertEqual(self.eligibility("LINE-A").status_code, 404)

    def test_demo_changes_do_not_change_the_snapshot_or_old_evidence(self):
        original = self.comparison()
        path = self.sources / "questions.json"
        path.write_text(path.read_text().replace(REQUESTED_AT, "2026-11-30T12:00:00Z"))
        self.service.import_dataset(self.sources)
        changed = self.comparison()
        self.assertEqual(changed["snapshot_id"], original["snapshot_id"])
        self.assertNotEqual(changed["requested_at"], original["requested_at"])
        self.assertEqual(changed["cases"][1]["status"], "eligible")
        path.unlink()
        self.service.import_dataset(self.sources)
        self.assertEqual(self.comparison()["cases"], [])
        old = original["cases"][1]
        self.assertEqual(self.client.get(ELIGIBILITY_URL + "?" + urlsplit(old["web_path"]).query).json(), old)
        with closing(sqlite3.connect(self.snapshot)) as db:
            stored = db.execute("SELECT payload FROM snapshots").fetchall()
        self.assertEqual(len(stored), 1)
        self.assertEqual(set(json.loads(stored[0][0])), {"orders", "order_lines", "events", "policies"})

    def pre_split_snapshot(self):
        payload = read_dataset(self.sources).model_dump(mode="json")
        payload["comparison"] = [
            {"id": f"RET-Q0{index}", "order_line_ids": [line], "requested_at": REQUESTED_AT}
            for index, line in enumerate(["LINE-A", "LINE-B"], 1)
        ]
        canonical = json.dumps(payload, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
        digest = sha256(f"{MAPPING_VERSION}\0{canonical}".encode()).hexdigest()
        return canonical, digest

    def test_pre_split_json_and_sqlite_pins_keep_the_original_digest(self):
        canonical, digest = self.pre_split_snapshot()
        self.legacy.parent.mkdir(parents=True)
        self.legacy.write_text(json.dumps(json.loads(canonical), indent=2))
        self.assertEqual(self.comparison()["snapshot_id"], digest)
        old = self.eligibility("LINE-B").json()
        self.service.import_dataset(self.sources)
        self.assertNotEqual(self.comparison()["snapshot_id"], digest)
        with patch.object(api, "service", RetailReturnsService(self.sources, self.snapshot)):
            self.assertEqual(self.eligibility(
                "LINE-B", snapshot_id=digest, evaluation_version=EVALUATION_VERSION,
            ).json(), old)

    def test_malformed_optional_questions_disable_only_the_demo(self):
        questions_file = self.sources / "questions.json"
        questions = json.loads(questions_file.read_text())
        questions["questions"][0]["order_line_ids"] = []
        questions_file.write_text(json.dumps(questions))
        self.service.import_dataset(self.sources)
        self.assertEqual(self.comparison()["cases"], [])
        self.assertEqual(self.eligibility("LINE-B").json()["reason_code"], "outside_window")

    def test_unrelated_or_unreadable_review_files_never_replace_decision_inputs(self):
        original = self.eligibility("LINE-B").json()
        questions = self.sources / "questions.json"
        for content in (questions.read_text().replace("LINE-A", "ABSENT"), "{"):
            questions.write_text(content)
            (self.sources / "rules.json").write_text("{")
            self.service.import_dataset(self.sources)
            self.assertEqual(self.comparison()["cases"], [])
            self.assertEqual(self.eligibility("LINE-B").json(), original)

    def test_old_sqlite_pair_still_works_without_bundled_questions(self):
        canonical, digest = self.pre_split_snapshot()
        self.snapshot.parent.mkdir(parents=True)
        with closing(sqlite3.connect(self.snapshot)) as db, db:
            db.executescript("""
                PRAGMA user_version = 1;
                CREATE TABLE snapshots(snapshot_id TEXT PRIMARY KEY, mapping_version TEXT, payload TEXT);
                CREATE TABLE active_snapshot(slot INTEGER PRIMARY KEY, snapshot_id TEXT REFERENCES snapshots);
            """)
            db.execute("INSERT INTO snapshots VALUES (?, ?, ?)", (digest, MAPPING_VERSION, canonical))
            db.execute("INSERT INTO active_snapshot VALUES (1, ?)", (digest,))
        shutil.rmtree(self.sources)
        comparison = self.comparison()
        self.assertEqual(comparison["snapshot_id"], digest)
        self.assertEqual([c["status"] for c in comparison["cases"]], ["eligible", "ineligible"])

    def test_import_rejects_shipment_after_known_delivery(self):
        events = self.sources / "fulfillment_events.csv"
        events.write_text(events.read_text().replace(
            "EV-A-SHIP,LINE-A,shipped,2026-11-14T08:00:00Z",
            "EV-A-SHIP,LINE-A,shipped,2026-11-17T08:00:00Z",
        ))
        with self.assertRaisesRegex(ValueError, "Shipment EV-A-SHIP occurs after delivery"):
            self.service.import_dataset(self.sources)
        self.assertFalse(self.snapshot.exists())
