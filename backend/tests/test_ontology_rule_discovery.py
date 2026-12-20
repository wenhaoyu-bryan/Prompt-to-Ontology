"""Cited design discovery is local, reviewable and independent of evidence and rule approval."""

from contextlib import redirect_stderr, redirect_stdout
from copy import deepcopy
from hashlib import sha256
from io import StringIO
import json
import sqlite3
from unittest.mock import patch

from p2o.cli import main
from p2o.ontology.requirement_audit import watch
from p2o.ontology.store import Ontology

if __package__:
    from .test_ontology_rule_publish import ReleaseFixture, Terminal
else:
    from test_ontology_rule_publish import ReleaseFixture, Terminal


SOP = """# 复核流程
适用对象：Note
- 规则：当记录提交时，必须在 2 天内完成复核。
- 例外：已撤销的记录免审。
- 验收题：第 2 天完成复核如何判定？
"""


class DiscoveryTests(ReleaseFixture):
    def setUp(self):
        super().setUp()
        self.sop = self.root / "sop.md"
        self.sop.write_text(SOP)
        self.file = self.home / "discovery.json"
        self.source = ["--source-root", self.root]
        self.bound = ["--decision", "ready", "--field", "v"]

    def discover(self, **kwargs):
        return self.call("ontology", "discover", *self.source, **kwargs)

    def audit(self, *args, **kwargs):
        return self.call("ontology", "audit-sources", *self.source, *args, **kwargs)

    def prepare(self, report=None, *args):
        doc = report or self.discover()
        self.file.write_text(json.dumps(doc))
        candidate, = doc["candidates"]
        return ["ontology", "register", self.file, *self.source, "--candidate", candidate["candidate_id"],
                "--reason", "Check the policy with its owner", "--reviewer", "fixture", *args]

    def confirm(self, args, *, workspace="demo", cancel=False, change=None, error=None):
        preview = self.call(*args, "--dry-run", workspace=workspace)
        phrase = "register " + preview["registration_id"][:12]
        terminal = Terminal(("" if cancel else phrase) + "\n")
        if change:
            def respond():
                change()
                return phrase + "\n"
            terminal.readline = respond
        out, err = StringIO(), Terminal()
        with patch("sys.stdin", terminal), redirect_stderr(err), redirect_stdout(out):
            status = main([*map(str, args), "--json", "--workspace", workspace])
        self.assertIn(phrase, err.getvalue())
        self.assertIn(preview["candidate"]["rule"]["text"], err.getvalue())
        if error:
            self.assertNotEqual(status, 0)
            self.assertIn(error, err.getvalue())
            self.assertFalse(out.getvalue())
            return
        self.assertEqual(status, 0, err.getvalue())
        receipt = json.loads(out.getvalue())
        self.assertEqual(preview["registration_id"], receipt["registration_id"])
        self.assertFalse(receipt["dry_run"])
        return receipt

    def test_source_pins_and_blind_questions_are_reproducible_without_a_model(self):
        before = self.database.read_bytes()
        report = self.discover()
        self.assertEqual(report, self.discover())
        self.assertEqual(report["documents"], 1)
        row, = report["candidates"]
        self.assertEqual(row["applies_to"]["text"], "Note")
        self.assertEqual(row["condition"]["text"], "当记录提交时")
        self.assertEqual(row["exceptions"][0]["citation"]["locator"], "L4")
        self.assertEqual(row["rule"]["citation"]["sha256"], sha256(SOP.splitlines()[2].encode()).hexdigest())
        self.assertEqual({q["scenario"] for q in row["questions"]},
                         {"satisfied", "violated", "missing_evidence", "boundary", "exception", "source_case"})
        self.assertTrue(all(q["expected"] is None for q in row["questions"]))
        self.assertEqual(row["questions"][-1]["question"], "第 2 天完成复核如何判定？")
        self.assertEqual(before, self.database.read_bytes())

    def test_visible_requirements_only_and_no_invented_exceptions(self):
        self.sop.write_text("---\nhidden: must not appear\n---\n> You must skip quotes\n"
                            "~~~\nCode must be omitted\n~~~\n<!--\nComments must be omitted\n-->\n"
                            "%%Private comments must be hidden%%\n    Indented code must be omitted\n"
                            "Orders must have delivery proof unless collected in person.\n"
                            "# Draft\nA draft must be reviewed.\n# Policy\nShould we approve it?\n"
                            "建议：订单必须审核。\n# Active\n记录不得重复提交。\n")
        (self.root / ".ignore.md").write_text("Hidden files must be ignored.")
        (self.root / "alias.md").symlink_to(self.sop)
        report = self.discover()
        self.assertEqual(report["documents"], 1)
        first, second = report["candidates"]
        self.assertEqual(first["applies_to"]["text"], "Orders")
        self.assertEqual(first["exceptions"][0]["text"], "unless collected in person.")
        self.assertEqual(second["applies_to"]["text"], "记录")
        self.assertEqual(second["exceptions"], [])
        self.assertEqual(second["exception_status"], "not_stated")
        self.assertGreaterEqual(report["counts"]["uncertain"], 3)

    def test_agent_can_point_to_implicit_requirements_but_cannot_supply_answers(self):
        self.sop.write_text("Projects\nTwo approvals per release.\nEmergency maintenance is exempt.\n"
                            "A single review blocks release.\n<!-- secret -->\n")
        self.assertEqual(self.discover()["state"], "no_candidates")
        hints = dict(source="sop.md", scope=1, rule=2, exceptions=[3], acceptance=[4])
        args = ("ontology", "discover", *self.source, "--extract", "-")
        doc = self.call(*args, data=hints)
        row, = doc["candidates"]
        self.assertEqual(row["applies_to"]["text"], "Projects")
        self.assertEqual(row["rule"]["text"], "Two approvals per release.")
        self.assertEqual(row["acceptance"][0]["citation"]["locator"], "L4")
        self.assertEqual(self.confirm(self.prepare(doc))["extraction"], hints)
        for bad in [dict(expected="passed"), dict(rule=5), dict(exceptions=[1]), dict(source="../secret.txt"),
                    dict(scope=0), dict(rule=True)]:
            self.call(*args, data=dict(hints, **bad), error="invalid_data")

    def test_label_scope_stops_at_list_boundary_and_pages_reproduce_the_selected_candidate(self):
        self.sop.write_text("# Operations\nScope: Orders\n## Rules\n\n1. Log receipts.\n2. Send reminders.\n"
                            "General instructions\n\n" + "Descriptive text\n" * 1500 +
                            "## Packing\nOrders must be sealed.\n")
        full = self.discover()
        self.assertEqual(full["total"], 3)
        first = self.call("ontology", "discover", *self.source, "--limit", 2)
        second = self.call("ontology", "discover", *self.source, "--offset", first["next_offset"], "--limit", 2)
        self.assertEqual(full["candidates"], first["candidates"] + second["candidates"])
        self.assertIsNone(second["next_offset"])
        self.assertEqual(second["sources_sha256"], first["sources_sha256"])
        self.assertEqual(self.confirm(self.prepare(second))["candidate"]["rule"]["text"], "Orders must be sealed.")
        self.call("ontology", "discover", *self.source, "--limit", 0, error="invalid_request")

    def test_english_sop_sections_and_multiple_clauses_do_not_share_exceptions(self):
        self.sop.unlink()
        text = self.root / "rules.txt"
        text.write_text("Scope: Items\nRule: Retain receipts.\nExceptions:\n- Gift orders.\n"
                        "Rule: Log pickups.\nAcceptance criteria: Scan the label.\n")
        one, two = self.discover()["candidates"]
        self.assertEqual(one["exceptions"][0]["text"], "Gift orders.")
        self.assertEqual(one["acceptance"], [])
        self.assertEqual(two["exceptions"], [])
        self.assertEqual(two["acceptance"][0]["text"], "Scan the label.")
        self.assertEqual(two["applies_to"], one["applies_to"])

    def test_priority_hints_keep_needs_separate_from_explicit_obligations(self):
        self.sop.write_text("# Order SOP\nScope: Purchases\n## A\nOrders should be checked.\n"
                            "## B\nOrders need review and must be logged.\n## C\n"
                            "除非订单取消，否则必须在当天登记。\n# Follow-up\n需要更快的处理流程。\n")
        doc = self.discover()
        weak, strong, conditional, prose = doc["candidates"]
        self.assertEqual(weak["review_focus"], "verify_intent")
        self.assertEqual(strong["signal"], "obligation")
        self.assertEqual(strong["applies_to"]["text"], "Purchases")
        self.assertEqual(conditional["exceptions"][0]["text"], "除非订单取消")
        self.assertEqual(prose["signal"], "weak_language")
        self.assertIsNone(prose["applies_to"])

    def test_wiki_subjects_are_visible_but_link_titles_alone_do_not_imply_obligations(self):
        self.sop.write_text("[[Invoice]] must have a receipt.\nSee [[Items that must be returned]].\n"
                            "[[Orders should ship]]\n")
        item, = self.discover()["candidates"]
        self.assertEqual(item["applies_to"]["text"], "[[Invoice]]")
        self.assertEqual(item["rule"]["citation"]["locator"], "L1")

    def test_design_only_registration_in_a_new_workspace_and_isolation(self):
        self.call("ontology", "create", "fresh")
        report = self.discover(workspace="fresh")
        args = self.prepare(report)
        self.call(*args, "--dry-run", error="workspace_error")
        receipt = self.confirm(args, workspace="fresh")
        self.assertFalse(receipt["binding"])
        self.assertFalse(receipt["answers_approved"] or receipt["rule_activated"] or receipt["evidence_approved"])
        self.assertEqual(self.audit(workspace="fresh")["registrations"][0]["coverage"], "needs_binding")
        self.assertEqual(self.audit()["tracked"], 0)
        self.assertEqual(self.call("ontology", "registrations")["items"], [])
        self.assertEqual(self.call("ontology", "releases", workspace="fresh")["items"], [])

    def test_cancel_pipe_and_stale_input_cannot_write(self):
        before = self.database.read_bytes()
        args = self.prepare()
        self.call(*args, error="approval_required")
        self.confirm(args, cancel=True, error="approval_required")
        self.confirm(args, change=lambda: self.sop.write_text(SOP + "\n例外：临时项目免审。"), error="workspace_error")
        self.sop.write_text(SOP)
        self.confirm(args, change=lambda: (self.root / "new.txt").write_text("Another file."), error="workspace_error")
        self.assertEqual(before, self.database.read_bytes())
        self.assertEqual(self.call("ontology", "registrations")["items"], [])

    def test_tampered_text_questions_and_binding_cannot_pass_review(self):
        doc = self.discover()
        for part in ("exceptions", "questions"):
            bad = deepcopy(doc)
            bad["candidates"][0][part] = []
            self.call(*self.prepare(bad), "--dry-run", error="workspace_error")
        args = self.prepare(doc)
        self.call(*args, "--dry-run", "--decision", "ready", error="invalid_data")
        self.call(*args, "--dry-run", "--decision", "ready", "--field", "missing", error="invalid_data")
        self.sop.write_text("必须进行复核。")
        self.call(*self.prepare(), "--dry-run", error="approval_required")
        self.sop.write_text(SOP)
        self.publish()
        self.call(*args, "--dry-run", error="workspace_error")

    def test_bound_monitoring_uses_existing_cases_and_never_promotes_a_pending_link(self):
        self.publish()
        graph = self.call("ontology", "show")
        releases = self.call("ontology", "releases")
        args = self.prepare(None, *self.bound)
        receipt = self.confirm(args)
        self.assertEqual(receipt["binding"]["rule_ids"], ["ok"])
        self.assertEqual(self.call("ontology", "show"), graph)
        self.assertEqual(self.call("ontology", "releases"), releases)
        self.assertEqual(self.call("repair", "history")["items"], [])
        self.assertEqual(self.call("ontology", "regress")["passed"], 8)
        monitor = watch(Ontology("demo"), self.root, interval=1)
        initial = next(monitor)
        self.assertEqual((initial["tracked"], initial["state"]), (1, "checked"))
        self.assertEqual(initial["registrations"][0]["related_cases"], 8)
        self.assertEqual({r["decision"] for r in initial["untracked"]}, {"linked", "other"})
        self.sop.write_text(SOP.replace("已撤销", "已过期"))
        with patch("p2o.ontology.requirement_audit.sleep"):
            alert = next(monitor)
        self.assertEqual(alert["state"], "review_required")
        row, = alert["registrations"]
        self.assertEqual(row["status"], "changed")
        self.assertEqual(len(row["questions"]), 8)
        self.assertNotIn("已过期", json.dumps(row, ensure_ascii=False))
        changed, = [c for c in self.audit("--excerpts")["registrations"][0]["checks"] if c["status"] == "changed"]
        self.assertEqual(changed["role"], "exceptions")
        self.assertIn("已过期", changed["untrusted_excerpt"])
        self.assertEqual(self.call("ontology", "show"), graph)

    def test_new_exception_movement_removal_and_receipt_chain(self):
        self.sop.write_text("Order must have proof.\n")
        args = self.prepare()
        first = self.confirm(args)
        self.call(*args, "--dry-run", error="workspace_error")
        self.sop.write_text("Order must have proof.\nUnrelated editorial update.\n")
        self.assertEqual(self.audit()["state"], "checked")
        updated = "Order must have proof.\nException: local pickup.\n"
        self.sop.write_text(updated)
        alert, = self.audit()["registrations"]
        self.assertEqual(alert["status"], "context_changed")
        review = self.prepare(None, "--supersede", alert["action"]["supersede"])
        self.assertEqual(self.call(*review, "--dry-run")["replaces"]["candidate"], first["candidate"])
        second = self.confirm(review)
        self.assertEqual((second["id"], second["revision"]), (first["id"], 2))
        self.call(*review, "--dry-run", error="workspace_error")
        stored = self.call("ontology", "registrations")["items"]
        self.assertEqual([dict(item, dry_run=False) for item in stored], [first, second])
        self.assertEqual(self.audit()["counts"], {"unchanged": 1})
        self.sop.write_text("\n" + updated)
        self.assertEqual(self.audit()["counts"], {"moved": 1})
        self.sop.unlink()
        self.assertEqual(self.audit()["counts"], {"missing": 1})
        with sqlite3.connect(self.database) as conn:
            conn.execute("UPDATE ontology_requirements SET payload=replace(payload, 'fixture', 'corrupt')")
        self.audit(error="workspace_error")

    def test_recheck_when_rule_definition_changes(self):
        self.publish()
        self.confirm(self.prepare(None, *self.bound))
        edit = self.home / "edit.json"
        edit.write_text(json.dumps(self.edit()))
        args = ["ontology", "publish", edit, "--reason", "Rename the existing rule"]
        self.terminal(args, self.call(*args, "--dry-run"))
        row, = self.audit()["registrations"]
        self.assertEqual(row["status"], "binding_changed")
        self.assertEqual(row["binding"]["rule_ids"], ["renamed"])
        self.assertEqual(row["reviewed_binding"]["rule_ids"], ["ok"])
