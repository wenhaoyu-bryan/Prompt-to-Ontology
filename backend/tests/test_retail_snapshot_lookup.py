"""A derived SQLite lookup must agree with full snapshot evaluation."""

from contextlib import closing
from datetime import datetime
from pathlib import Path
import shutil
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from retail_returns import lookup
from retail_returns.service import OrderLineNotFoundError, RetailReturnsService, evaluate, read_snapshot


FIXTURE = Path(__file__).resolve().parents[2] / "sample-data" / "retail-returns"
AT = datetime.fromisoformat("2026-12-06T12:00:00Z")


class SnapshotLookupTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.shop = self.root / "shop"
        shutil.copytree(FIXTURE, self.shop)
        self.db = self.root / "shop.sqlite3"
        self.service = RetailReturnsService(self.shop, self.db)
        self.enterContext(patch.object(lookup, "MIN_CHARS", 0))
        self.service.import_dataset(self.shop)

    def sql(self, statement):
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute(statement)

    def test_restricted_reads_match_full_reads_with_non_ascii_and_unusual_ids(self):
        with (self.shop / "orders.csv").open("a") as f:
            f.write('orders,2026-11-11T12:00:00Z\n')
        with (self.shop / "order_lines.csv").open("a") as f:
            f.write('灯.7,orders,X,"Desk ""lamp"" 🌱",false\n')
        with (self.shop / "fulfillment_events.csv").open("a") as f:
            f.write('policies,灯.7,delivered,2026-11-23T12:00:00Z\n')
        self.service.import_dataset(self.shop)
        fresh = RetailReturnsService(self.root / "gone", self.db)
        full = fresh.load_snapshot()
        ids = ("LINE-B", "灯.7", "LINE-C", "LINE-B")
        subset = read_snapshot(fresh.store, None, line_ids=ids)
        self.assertEqual(set(subset.dataset.order_lines), set(ids))
        self.assertEqual(subset.snapshot_id, full.snapshot_id)
        for key in full.dataset.order_lines:
            self.assertEqual(fresh.check_return_eligibility(key, AT), evaluate(full.dataset, key, AT))
        with self.assertRaises(OrderLineNotFoundError):
            fresh.check_return_eligibility("other", AT)
        self.assertEqual(len(fresh.load().order_lines), 6)

    def test_absent_or_stale_offsets_fall_back_without_writing_and_reimport_rebuilds(self):
        expected = self.service.check_return_eligibility("LINE-B", AT)
        for change in (
            "UPDATE return_offsets_v1 SET delivery_pos = NULL WHERE line_id = 'LINE-B'",
            "DELETE FROM return_offsets_v1 WHERE line_id = 'LINE-B'",
            "DROP TABLE return_offsets_v1",
        ):
            self.sql(change)
            before = self.db.read_bytes()
            self.assertEqual(self.service.check_return_eligibility("LINE-B", AT), expected)
            self.assertEqual(before, self.db.read_bytes())
            self.service.import_dataset(self.shop)
            subset = read_snapshot(self.service.store, None, line_ids=("LINE-B",))
            self.assertEqual(list(subset.dataset.order_lines), ["LINE-B"])

    def test_hash_mismatch_never_uses_the_index(self):
        self.sql("UPDATE snapshots SET payload = replace(payload, 'EV-A-DEL', 'EV-X-DEL')")
        with self.assertRaisesRegex(ValueError, "does not match its ID"):
            self.service.check_return_eligibility("LINE-B", AT)

    def test_old_snapshot_retains_its_own_offsets_after_policy_replacement(self):
        old = self.service.check_return_eligibility("LINE-B", AT)
        path = self.shop / "policies.json"
        path.write_text(path.read_text().replace('"return_window_days": 14', '"return_window_days": 21'))
        self.service.import_dataset(self.shop)
        current = self.service.check_return_eligibility("LINE-B", AT)
        self.assertEqual((old.status, current.status), ("ineligible", "eligible"))
        self.assertEqual(self.service.check_return_eligibility(
            "LINE-B", AT, snapshot_id=old.snapshot_id, evaluation_version=old.evaluation_version,
        ), old)
