"""Local CLI acceptance without HTTP, a running database or sample questions."""

from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime
from io import StringIO
import json
from pathlib import Path
import shutil
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from p2o import cli
from p2o.execution import ExecutionRequest, Scope, SnapshotRequestError
from retail_returns import package as returns_package
from retail_returns.service import (
    RETURN_ELIGIBILITY, RetailReturnsService, build_snapshot, check_returns, evaluate, read_dataset, read_snapshot,
)
from retail_returns.snapshots import SnapshotStore


FIXTURE = Path(__file__).resolve().parents[2] / "sample-data" / "retail-returns"
AT = "2026-12-06T12:00:00Z"
COMMAND = ["check", "return-eligibility"]


class LocalCheckTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.shop = self.root / "shop 1"
        self.shop.mkdir()
        for file in ["orders.csv", "order_lines.csv", "fulfillment_events.csv", "policies.json"]:
            shutil.copyfile(FIXTURE / file, self.shop / file)
        self.db = self.root / "test #1.sqlite3"
        self.service = RetailReturnsService(self.shop, self.db)
        self.args = [*COMMAND, "--data", str(self.shop), "--at", AT]
        self.stored = [*COMMAND, "--db", str(self.db), "--at", AT]

    def invoke(self, *args, expected=0):
        out, err = StringIO(), StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = cli.main([*args, "--json"])
        self.assertEqual(code, expected, err.getvalue())
        self.assertEqual((out if expected else err).getvalue(), "")
        return json.loads((err if expected else out).getvalue())

    def test_one_snapshot_per_batch_preserves_order_and_evidence(self):
        ids = ["LINE-C", "LINE-B", "LINE-D2", "LINE-A", "LINE-D1"]
        lines = [arg for line_id in ids for arg in ("--line", line_id)]
        with patch.object(returns_package, "read_dataset", wraps=returns_package.read_dataset) as load:
            batch = self.invoke(*self.args, *lines)
            load.assert_called_once_with(self.shop)
        self.assertEqual(set(self.root.iterdir()), {self.shop})
        self.assertEqual(batch["schema_version"], "p2o.check.v1")
        self.assertEqual(batch["workspace"], "retail-returns")
        self.assertEqual(batch["capability"], "return-eligibility")
        self.assertEqual(batch["subject_type"], "OrderLine")
        rows = batch["decisions"]
        self.assertEqual([r["order_line_id"] for r in rows], ids)
        self.assertEqual([r["status"] for r in rows], ["unknown", "ineligible", "ineligible", "eligible", "eligible"])
        self.assertEqual(rows[0]["missing_evidence"], ["delivery_event"])
        self.assertEqual(rows[1]["evidence"]["delivery"]["record_id"], "EV-B-DEL")
        self.assertEqual(rows[2]["reason_code"], "final_sale")
        self.assertEqual(len({r["snapshot_id"] for r in rows}), 1)
        self.service.import_dataset(self.shop)
        before = self.db.read_bytes()
        with patch.object(SnapshotStore, "read", autospec=True, side_effect=SnapshotStore.read) as read:
            self.assertEqual(self.invoke(*self.stored, *lines), batch)
            read.assert_called_once()
        self.assertEqual(self.db.read_bytes(), before)

    def test_custom_record_without_questions_or_an_application(self):
        for name, row in [
            ("orders.csv", "ORDER-X,2026-12-01T09:00:00Z"),
            ("order_lines.csv", "ITEM-X,ORDER-X,X,Blue bowl,false"),
            ("fulfillment_events.csv", "ARRIVAL-X,ITEM-X,delivered,2026-12-04T10:00:00Z"),
        ]:
            path = self.shop / name
            header = path.read_text().splitlines()[0]
            path.write_text(f"{header}\n{row}\n")
        with patch.object(sqlite3, "connect", side_effect=AssertionError("file checks must stay in memory")):
            decision, = self.invoke(*self.args, "--line", "ITEM-X")["decisions"]
        self.assertEqual(decision["status"], "eligible")
        self.assertEqual(decision["evidence"]["delivery"]["record_id"], "ARRIVAL-X")

    def test_pins_match_the_input_and_never_fall_back(self):
        first = self.invoke(*self.args, "--line", "LINE-B")
        decision, = first["decisions"]
        pin = ["--snapshot-id", decision["snapshot_id"], "--evaluation-version", decision["evaluation_version"]]
        self.assertEqual(self.invoke(*self.args, "--line", "LINE-B", *pin), first)
        book = self.shop / "policies.json"
        book.write_text(book.read_text().replace('"return_window_days": 14', '"return_window_days": 21'))
        for source in (self.args, self.stored):
            response = self.invoke(*source, "--line", "LINE-B", *pin, expected=3)
            self.assertEqual(response["error"]["code"], "snapshot_unavailable")
        self.assertFalse(self.db.exists())
        self.assertEqual(self.invoke(*self.args, "--line", "LINE-B")["decisions"][0]["status"], "eligible")

    def test_invalid_requests_and_sources_never_emit_partial_decisions(self):
        for command, code, error in [
            ([*COMMAND, "--line", "LINE-A", "--at", AT], 2, "invalid_request"),
            ([*COMMAND, "--data", "", "--line", "LINE-A", "--at", AT], 2, "invalid_request"),
            ([*self.args, "--line", "LINE-A", "--db", str(self.db)], 2, "invalid_request"),
            ([*self.args, "--line", ""], 2, "invalid_request"),
            ([*self.args, "--line", "LINE-B", "--snapshot-id", "v1"], 2, "invalid_request"),
            ([*self.args, "--line", "LINE-B", "--evaluation-version", "v1"], 2, "invalid_request"),
            ([*self.args, "--line", "LINE-A", "--line", "absent"], 3, "subject_not_found"),
            ([*self.stored, "--line", "LINE-B"], 3, "snapshot_unavailable"),
            ([*self.stored, "--line", "LINE-C", "--snapshot-id", "missing", "--evaluation-version", "v0"],
             3, "evaluator_unavailable"),
        ]:
            with self.subTest(command=command):
                self.assertEqual(self.invoke(*command, expected=code)["error"]["code"], error)
        self.assertFalse(self.db.exists())
        self.db.write_bytes(b"not a snapshot")
        self.assertEqual(self.invoke(*self.stored, "--line", "LINE-A", expected=3)["error"]["code"], "source_unavailable")
        self.assertEqual(self.db.read_bytes(), b"not a snapshot")
        events = self.shop / "fulfillment_events.csv"
        events.write_text("event_id,order_line_id,event_type\n")
        error = self.invoke(*self.args, "--line", "LINE-C", expected=3)["error"]
        self.assertEqual(error["code"], "invalid_data")
        self.assertIn("event_at", error["message"])
        events.unlink()
        error = self.invoke(*self.args, "--line", "LINE-C", expected=3)["error"]
        self.assertEqual(error["code"], "source_unavailable")

    def test_invalid_or_ambiguous_time(self):
        for value in ["2026-11-01T00:00:00Z", AT[:-1], AT[:-1] + "+01:00", "2026-02-30T01:02:03Z", "123"]:
            with self.subTest(value=value):
                error = self.invoke(*COMMAND, "--data", str(self.shop), "--line", "LINE-B", "--at", value, expected=2)
                self.assertEqual(error["error"]["code"], "invalid_request")

    def test_wrong_scope_is_rejected_before_reading_any_records(self):
        load = Mock()
        for scope in [
            Scope("pet-food", "return-eligibility", "OrderLine"),
            Scope("retail-returns", "publish", "OrderLine"),
            Scope("retail-returns", "return-eligibility", "Order"),
        ]:
            request = ExecutionRequest(scope, ("LINE-B",), datetime.fromisoformat(AT))
            with self.assertRaises(SnapshotRequestError):
                check_returns(request, load)
        load.assert_not_called()

    def test_each_request_resolves_current_data_again(self):
        request = ExecutionRequest(RETURN_ELIGIBILITY, ("LINE-B", "LINE-C"), datetime.fromisoformat(AT))
        self.service.import_dataset(self.shop)

        def resolve(pin):
            return read_snapshot(self.service.store, pin)

        first = check_returns(request, resolve)
        events = self.shop / "fulfillment_events.csv"
        events.write_text("\n".join(row for row in events.read_text().splitlines() if "EV-B-DEL" not in row))
        self.service.import_dataset(self.shop)
        second = check_returns(request, resolve)
        self.assertEqual(first.decisions[0].status, "ineligible")
        self.assertEqual(second.decisions[0].status, "unknown")
        self.assertNotEqual(first.decisions[0].snapshot_id, second.decisions[0].snapshot_id)

    def test_in_memory_edits_do_not_reuse_another_snapshots_delivery(self):
        at = datetime.fromisoformat(AT)
        original = read_dataset(self.shop)
        events = {k: v for k, v in original.events.items() if k != "EV-B-DEL"}
        edited = original.model_copy(update={"events": events})
        request = ExecutionRequest(RETURN_ELIGIBILITY, ("LINE-B",), at)
        before = evaluate(original, "LINE-B", at)
        after, = check_returns(request, lambda _: build_snapshot(edited)).decisions
        self.assertEqual(after, evaluate(edited, "LINE-B", at))
        self.assertEqual(after.status, "unknown")
        self.assertIsNone(after.evidence.delivery)
        self.assertNotEqual(before.snapshot_id, after.snapshot_id)
        self.assertEqual(before.evidence.delivery.record_id, "EV-B-DEL")

    def test_batch_rejects_mixed_subjects_and_provenance(self):
        at = datetime.fromisoformat(AT)
        source = build_snapshot(read_dataset(self.shop))
        row = evaluate(source.dataset, "LINE-A", at)
        request = ExecutionRequest(RETURN_ELIGIBILITY, ("LINE-A",), at)
        for tamper in ({"order_line_id": "LINE-B"}, {"mapping_version": "other"}, {"snapshot_id": "other"}):
            wrong = row.model_copy(update=tamper)
            with self.subTest(tamper=tamper), patch("retail_returns.service.bind_returns", return_value=lambda *_: wrong):
                with self.assertRaisesRegex(ValueError, "does not match"):
                    check_returns(request, lambda _: source)
