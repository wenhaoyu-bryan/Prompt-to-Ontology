"""Repair only explicit, reviewed claims. The CLI and the installed wheel use the same service."""

from contextlib import redirect_stderr, redirect_stdout
from copy import deepcopy
from hashlib import sha256
from io import StringIO
import json
import os
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from p2o.cli import main
from p2o.ontology.repair import apply_reviewed
from p2o.ontology.store import Ontology
from p2o.workspace import ApprovalRequired, Workspace, WorkspaceError


DEMO = Path(__file__).resolve().parents[2] / "sample-data" / "project-records"
AT = "2026-03-20T00:00:00Z"


def decision(name, binding):
    return {"name": name, "subject_type": "Note", "bindings": {"v": binding}, "policy": {
        "format": "p2o.rules.v1", "rules": [{"id": "ok", "require": {"field": "v", "op": "eq", "value": True}}]}}


def note(key, **props):
    return {"type": "Note", "id": key, "properties": props}


def edge(key, start, end, **props):
    return {"type": "CITES", "id": key, "source_id": start, "target_id": end, "properties": props}


class RepairFixture(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, P2O_HOME=str(self.home)))
        self.root = self.home / "docs"
        self.root.mkdir()
        self.database = Workspace("demo").path
        self.call("ontology", "create", "demo")

    def call(self, *args, data=None, error=None, workspace="demo"):
        out, err = StringIO(), StringIO()
        opts = list(map(str, args))
        if opts[:2] != ["ontology", "create"]:
            opts.extend(["--workspace", workspace])
        if opts[0] == "repair" and opts[1] != "history":
            opts.extend(["--source-root", str(self.root)])
        with patch("sys.stdin", StringIO(json.dumps(data))), redirect_stdout(out), redirect_stderr(err):
            code = main([*opts, "--json"])
        if error:
            self.assertNotEqual(code, 0)
            self.assertFalse(out.getvalue())
            self.assertEqual(json.loads(err.getvalue())["error"]["code"], error)
            return
        self.assertEqual(code, 0, err.getvalue())
        return json.loads(out.getvalue())

    def setup_notes(self, *rules, facts=None, relations=None, count=3, cardinality="MANY_TO_MANY"):
        schema = {"object_types": [{"name": "Note", "properties": [
            {"name": "open", "type": "boolean"}, {"name": "name", "type": "string"}]}],
            "link_types": [{"name": "CITES", "source_type": "Note", "target_type": "Note",
                            "properties": [{"name": "checked", "type": "boolean"}], "cardinality": cardinality}]}
        return self.call("ontology", "apply", "-", data={
            "schema": schema, "facts": facts or [note(str(i)) for i in range(count)],
            "relations": relations or [], "decisions": list(rules) or [
                decision("out", {"path": [{"link": "CITES"}], "select": "exists"})]})

    def propose(self, *args, **kwargs):
        return self.call("repair", "propose", "--at", AT, *args, **kwargs)

    def wiki(self, *args, **kwargs):
        return self.propose("--markdown-type", "Note", "--wiki-link", "CITES", "--property", "open",
                            *args, **kwargs)

    def raw(self, *rows):
        (self.root / "log.jsonl").write_text("".join(json.dumps(row) + "\n" for row in rows))
        return self.propose("--records", "log.jsonl")

    def project(self, rejected=False):
        (self.root / "review-log.jsonl").write_bytes((DEMO / "review-log.jsonl").read_bytes())
        change = {"schema": json.loads((DEMO / "schema.json").read_text()),
                  "decisions": json.loads((DEMO / "decisions.json").read_text())["decisions"]}
        for kind in ("facts", "relations"):
            change[kind] = [json.loads(line) for line in (DEMO / f"{kind}.jsonl").read_text().splitlines()]
        change["relations"].pop()
        if rejected:
            change["facts"][4] = json.loads((DEMO / "rejected.json").read_text())["facts"][0]
        return self.call("ontology", "apply", "-", data=change)


class RepairTests(RepairFixture):
    def test_recover_incoming_edge_without_history_and_check_negative_verdict(self):
        base = self.project(rejected=True)
        original = self.database.read_bytes()
        report = self.propose("--records", "review-log.jsonl", "--snapshot-id", base["snapshot_id"])
        match, = report["matches"]
        self.assertEqual(match["gap"]["direction"], "in")
        self.assertEqual(match["gap"]["rule_ids"], ["acceptance"])
        self.assertEqual(match["record"]["id"], "R4")
        self.assertEqual(report["state"], "needs_review")
        self.assertEqual(report["impact"]["summary"]["after"]["failed"], 1)
        self.assertEqual(report["impact"]["summary"]["gaps_removed"], 1)
        self.assertEqual(report, self.call("repair", "review", "-", data=report))
        excerpt, = self.call("repair", "review", "-", "--excerpts", data=report)["excerpts"]
        self.assertEqual(sha256(excerpt["text"].encode()).hexdigest(), match["evidence"][0]["sha256"])
        self.call("repair", "apply", "-", data=report, error="approval_required")
        self.call("ontology", "apply", "-", data=report, error="invalid_data")
        self.assertEqual(original, self.database.read_bytes())

    def test_prose_has_only_bounded_leads_no_changes(self):
        self.project()
        (self.root / "record.md").write_text("V12\n" + "Did A1 approve V1?\n" * 5)
        doc = self.propose()
        row, = doc["unresolved"]
        self.assertTrue(row["more"])
        self.assertEqual([c["locator"] for c in row["mentions"]], ["L2", "L3", "L4"])
        self.assertNotIn("approve V1", json.dumps(doc))
        self.assertEqual(doc["state"], "no_proposal")
        self.assertIsNone(doc["impact"])
        with self.assertRaises(ApprovalRequired):
            apply_reviewed(Ontology("demo"), self.root, doc, approved_id=doc["proposal_id"])

    def test_approval_pins_workspace_source_preview_and_exact_changes(self):
        base = self.project()
        doc = self.propose("--records", "review-log.jsonl")
        db = Ontology("demo")
        original = self.database.read_bytes()
        with self.assertRaises(ApprovalRequired):
            apply_reviewed(db, self.root, doc, approved_id="yes")
        for key, value in [("workspace", "other"), ("changes", {"remove_decisions": ["delivery-ready"]}),
                           ("impact", {}), ("proposal_id", "forged")]:
            with self.assertRaises(ValueError):
                apply_reviewed(db, self.root, {**doc, key: value}, approved_id=doc["proposal_id"])
        path = self.root / "review-log.jsonl"
        content = path.read_bytes()
        path.write_bytes(content + b"\n")
        with self.assertRaises(WorkspaceError):
            apply_reviewed(db, self.root, doc, approved_id=doc["proposal_id"])
        self.assertEqual(original, self.database.read_bytes())
        path.write_bytes(content)
        result = apply_reviewed(db, self.root, doc, approved_id=doc["proposal_id"])
        self.assertEqual(result["snapshot_id"], doc["impact"]["snapshot_id"])
        self.assertEqual(result["state"], "applied")
        self.assertEqual(result["sources"]["pinned"], 1)
        self.assertEqual(self.call("ontology", "impact")["summary"]["after"]["passed"], 1)
        self.assertEqual(self.call("ontology", "impact", "--snapshot-id", base["snapshot_id"])
                         ["summary"]["after"]["unknown"], 1)
        self.call("repair", "review", "-", data=doc, error="workspace_error")
        self.propose("--snapshot-id", base["snapshot_id"], error="workspace_error")
        self.assertIsNone(self.propose("--records", path.name)["changes"])

    def test_markdown_explicit_links_only_and_no_alias_resolution(self):
        self.setup_notes()
        (self.root / "1.md").write_text("# One")
        (self.root / "2.md").write_text("# Two")
        body = ("---\nfoo: '[[2]]'\n---\n~~~md\n[[2]]\n~~~\n%%\n[[2]]\n%%\n<!-- [[2]] -->\n"
                "    [[2]]\n![[2]] \\[[2]] \x60[[2]]\x60\n2 and 0\n")
        source = self.root / "0.md"
        source.write_text("\x60example\n[[2]]\nend\x60\n> ~~~\n> [[2]]\n> ~~~\n"
                          "<pre>\n[[2]]\n</pre>\n<code>[[2]]</code>\n~~[[2]]~~\n")
        self.assertIsNone(self.wiki()["changes"])
        source.write_text(body)
        self.assertIsNone(self.wiki()["changes"])
        source.write_text(body + "unclosed \x60\x60\x60\n\n| [[1#sub\\|2]] | \x60[[2]]\x60 |\n[[1|again]]")
        result = self.wiki()
        row, = result["changes"]["relations"]
        self.assertEqual((row["source_id"], row["target_id"]), ("0", "1"))
        self.assertEqual(row["evidence"][0]["locator"], "L16")
        self.assertEqual(result, self.wiki())
        (self.root / "dup").mkdir()
        (self.root / "dup" / "1.md").write_text("# duplicate")
        self.assertIsNone(self.wiki()["changes"])
        self.call("repair", "review", "-", data=result, error="workspace_error")

    def test_terminal_cancel_then_accept_and_detect_source_change_while_reviewing(self):
        self.project()
        proposal = self.propose("--records", "review-log.jsonl")
        path = self.home / "review.json"
        path.write_text(json.dumps(proposal))
        before = self.database.read_bytes()

        def terminal(reply, edit=False):
            stdin, err, out = StringIO(), StringIO(), StringIO()
            stdin.isatty = err.isatty = lambda: True

            def readline():
                self.assertIn("Source (untrusted)", err.getvalue())
                self.assertIn("unknown -> passed", err.getvalue())
                if edit:
                    with (self.root / "review-log.jsonl").open("a") as source:
                        source.write("\n")
                return reply + "\n"

            stdin.readline = readline
            with patch("sys.stdin", stdin), redirect_stderr(err), redirect_stdout(out):
                code = main(["repair", "apply", str(path), "--workspace", "demo", "--source-root", str(self.root)])
            return code, out.getvalue()

        self.assertEqual(terminal("yes"), (3, ""))
        answer = "apply " + proposal["proposal_id"][:12]
        self.assertEqual(terminal(answer, edit=True), (3, ""))
        self.assertEqual(before, self.database.read_bytes())
        (self.root / "review-log.jsonl").write_bytes((DEMO / "review-log.jsonl").read_bytes())
        code, output = terminal(answer)
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(output)["snapshot_id"], proposal["impact"]["snapshot_id"])
        self.assertFalse(json.loads(output)["requires_revision"])
        self.assertIsNone(json.loads(output)["relation_review"])
        self.assertEqual(self.call("repair", "history", "--id", "1")["counts"]["accept"], 1)

    def test_targeted_search_still_surfaces_new_ambiguity_and_other_affected_decisions(self):
        self.setup_notes(decision("incoming", {"path": [{"link": "CITES", "direction": "in"}], "select": "exists"}),
                         decision("one", {"path": [{"link": "CITES"}], "property": "open"}),
                         facts=[note("0"), note("1", open=True), note("2")], relations=[
                             dict(edge("one", "0", "1"), evidence=[{"source": "0.md", "locator": "L1"}])])
        (self.root / "0.md").write_text("[[1]] [[2]]")
        (self.root / "1.md").write_text("[[2]]")
        (self.root / "2.md").write_text("No references")
        doc = self.wiki("--decision", "incoming", "--id", "2")
        self.assertEqual(len(doc["changes"]["relations"]), 2)
        self.assertEqual(doc["audited"], 6)
        self.assertEqual(doc["risks"], {"became_unknown": 1, "new_ambiguities": 1})
        draft = self.call("repair", "select", "-", data=doc)
        safe = next(i for i in draft["items"] if i["source_id"] == "1")
        result = self.call("repair", "select", "-", "--accept", safe["item_id"], data=draft)
        self.assertEqual(result["risks"], {"became_unknown": 0, "new_ambiguities": 0})
        self.assertEqual(result["impact"]["summary"]["status_changed"], 1)
        self.assertEqual(result["impact"]["summary"]["total"], 6)
        affected = {(r["decision"], r["subject_id"]): r["after"] for r in doc["impact"]["items"]}
        self.assertEqual(affected["incoming", "2"]["status"], "passed")
        self.assertEqual(affected["one", "0"]["status"], "unknown")
        self.assertIn("ambiguous_binding", [g["reason"] for g in affected["one", "0"]["gaps"]])
        self.wiki("--id", "0", error="invalid_data")
        self.wiki("--decision", "incoming", "--id", "absent", error="invalid_data")

    def test_scalar_conflict_uncited_duplicate_and_no_overwrite(self):
        self.setup_notes(decision("is-open", {"property": "open"}),
                         facts=[note("0"), note("1", open=True), note("2", open=True, name="unverified")])
        for ident, body in enumerate(["open: false", "open: false", "open: true"]):
            (self.root / f"{ident}.md").write_text("---\n" + body + "\n---\n")
        result = self.wiki()
        edit, = result["changes"]["facts"]
        self.assertEqual(edit["properties"], {"open": False})
        self.assertEqual(result["impact"]["summary"]["after"]["failed"], 1)
        self.assertEqual([r["reason"] for r in result["unresolved"]], ["conflicting_value", "incomplete_citation"])
        (self.root / "0.md").write_text("---\nopen: false\nopen: true\n---")
        (self.root / "1.md").write_text("---\nopen: true\n---")
        new = self.wiki()
        edit, = new["changes"]["facts"]
        self.assertEqual(edit["id"], "1")
        self.assertEqual([c["locator"] for c in new["unresolved"][0]["candidates"]], ["L2", "L3"])
        self.assertEqual(new["impact"]["summary"]["basis_changed"], 1)
        self.assertEqual(new["impact"]["summary"]["status_changed"], 0)

    def test_edge_field_preserves_other_citations_and_checks_endpoints(self):
        self.setup_notes(decision("checked", {"path": [{"link": "CITES"}], "edge_property": "checked"}),
                         relations=[dict(edge("E", "0", "1"), evidence=[{"source": "ref.md", "locator": "L1"}])])
        (self.root / "ref.md").write_text("0 cites 1")
        self.assertIsNone(self.raw(edge("E", "0", "2", checked=True))["changes"])
        doc = self.raw(edge("E", "0", "1", checked=False))
        row, = doc["changes"]["relations"]
        self.assertEqual(len(row["evidence"]), 2)
        self.assertEqual(row["properties"], {"checked": False})
        self.assertEqual(doc["impact"]["summary"]["after"]["failed"], 1)

    def test_conflicting_endpoints_cardinality_and_single_value_choices(self):
        self.setup_notes(decision("one", {"path": [{"link": "CITES"}], "property": "open"}),
                         cardinality="MANY_TO_ONE")
        for rows, reason in [([edge("x", "0", "9")], "missing_endpoint"),
                             ([edge("x", "0", "1"), edge("x", "0", "2")], "conflicting_link"),
                             ([edge("x", "0", "1"), edge("y", "0", "2")], "multiple_candidates")]:
            result = self.raw(*rows)
            self.assertIsNone(result["changes"])
            self.assertEqual(result["unresolved"][0]["reason"], reason)

    def test_conflicting_choices_on_the_opposite_side_cannot_break_cardinality(self):
        self.setup_notes(cardinality="ONE_TO_MANY")
        result = self.raw(edge("x", "0", "1"), edge("y", "2", "1"))
        self.assertIsNone(result["changes"])
        self.assertEqual([r["reason"] for r in result["unresolved"]].count("cardinality_conflict"), 2)

    def test_missing_property_after_link_recovery_stays_unknown(self):
        self.setup_notes(decision("one", {"path": [{"link": "CITES"}], "property": "open"}))
        report = self.raw(edge("E", "0", "1"))
        affected, = report["impact"]["items"]
        self.assertEqual(affected["after"]["status"], "unknown")
        gap, = affected["after"]["gaps"]
        self.assertEqual((gap["reason"], gap["state"]), ("missing_property:Note.open", "new"))
        self.assertEqual(report["impact"]["summary"]["gaps_added"], 1)

    def test_raw_records_are_scoped_typed_and_inert(self):
        self.setup_notes()
        outside = self.home / "other.jsonl"
        outside.write_text(json.dumps(edge("E", "0", "1")))
        (self.root / "alias.jsonl").symlink_to(outside)
        for path in (outside, "../other.jsonl", "alias.jsonl", "file.md"):
            self.propose("--records", path, error="invalid_data")
        path = self.root / "input.jsonl"
        for text in ['{"id":"0","type":"Note","id":"1"}', '{"type":"Note","id":"0","evidence":[]}',
                     '{"type":"Note","id":"0","properties":{"open":"true"}}', '{"command": "touch file"}']:
            path.write_text(text)
            self.propose("--records", path.name, error="invalid_data")

    def test_no_first_page_cutoff_and_no_decisions(self):
        self.assertEqual(self.propose()["audited"], 0)
        self.setup_notes(count=102)
        result = self.raw(edge("last", "99", "100"))
        self.assertEqual(result["matches"][0]["subject_id"], "99")
        self.assertEqual(len(result["unresolved"]), 101)
        self.assertEqual(result["impact"]["summary"]["total"], 102)


class SelectionTests(RepairFixture):
    def cycle(self):
        self.setup_notes()
        return self.raw(edge("a", "0", "1"), edge("b", "1", "2"), edge("c", "2", "0"))

    def choose(self, doc, *args, **kwargs):
        return self.call("repair", "select", "-", *args, data=doc, **kwargs)

    def confirm(self, doc, **kwargs):
        return apply_reviewed(Ontology("demo"), self.root, doc, approved_id=doc["proposal_id"],
                              reviewer="test-reviewer", **kwargs)

    def test_incremental_selection_rechecks_only_selected_inputs_without_writing(self):
        doc = self.cycle()
        before = self.database.read_bytes()
        draft = self.choose(doc)
        self.assertEqual(draft["counts"], {"accept": 0, "reject": 0, "pending": 3})
        self.assertIsNone(draft["changes"])
        self.assertIsNone(draft["impact"])
        with self.assertRaises(ApprovalRequired):
            self.confirm(draft)
        a, b, c = [item["item_id"] for item in draft["items"]]
        accepted = self.choose(draft, "--accept", a, "--accept", b)
        mixed = self.choose(accepted, "--pending", b, "--reject", c)
        self.assertNotEqual(mixed["proposal_id"], accepted["proposal_id"])
        self.assertEqual(mixed, self.choose(doc, "--reject", c, "--accept", a))
        self.assertEqual(mixed["original_proposal_id"], doc["proposal_id"])
        self.assertEqual(mixed["counts"], {"accept": 1, "reject": 1, "pending": 1})
        self.assertEqual([e["id"] for e in mixed["changes"]["relations"]], ["a"])
        comparison = self.call("ontology", "impact", "-", "--source-root", self.root, "--at", AT,
                               data=mixed["changes"])
        self.assertEqual(mixed["impact"], comparison)
        self.assertEqual(mixed, self.call("repair", "review", "-", data=mixed))
        self.call("repair", "apply", "-", data=mixed, error="approval_required")
        self.assertEqual(self.call("repair", "history")["items"], [])
        self.assertEqual(self.database.read_bytes(), before)

    def test_reasons_survive_restart_and_resume_excludes_rejections(self):
        draft = self.choose(self.cycle())
        ids = [item["item_id"] for item in draft["items"]]
        path = self.home / "choices.json"
        path.write_text(json.dumps([
            {"item_id": ids[0], "choice": "accept", "reason": "Checked the link"},
            {"item_id": ids[1], "choice": "reject", "reason": "Outside scope"},
            {"item_id": ids[2], "choice": "pending", "reason": "Ask the owner"},
        ]))
        mixed = self.choose(draft, "--choices", path)
        saved = self.confirm(mixed)
        self.assertEqual(saved["snapshot_id"], mixed["impact"]["snapshot_id"])
        self.assertEqual(saved["relations"], 1)
        self.assertEqual(saved["approval_id"], 1)
        receipt = self.call("repair", "history", "--id", 1)
        self.assertEqual(receipt["reviewer"], "test-reviewer")
        self.assertTrue(receipt["approved_at"])
        self.assertEqual(receipt["items"], mixed["items"])
        self.assertEqual(receipt["impact"], mixed["impact"]["summary"])
        self.assertNotIn("excerpts", receipt)
        self.assertEqual(receipt["base_snapshot_id"], draft["base_snapshot_id"])
        self.assertEqual(receipt["snapshot_id"], saved["snapshot_id"])
        resumed = self.call("repair", "resume", 1)
        self.assertEqual(resumed["base_revision"], saved["revision"])
        self.assertEqual([i["item_id"] for i in resumed["items"]], [ids[2]])
        self.assertEqual(resumed["items"][0]["reason"], "Ask the owner")
        self.assertEqual(resumed, self.call("repair", "review", "-", data=resumed))
        self.choose(resumed, "--accept", ids[1], error="invalid_data")
        result = self.confirm(self.choose(resumed, "--accept", ids[2]))
        self.assertEqual(result["relations"], 2)
        self.assertEqual(self.call("repair", "history", "--id", 2)["resumed_from"], 1)
        self.assertEqual(self.call("repair", "resume", 1)["items"], [])
        page = self.call("repair", "history", "--limit", 1)
        self.assertEqual(page["next_offset"], 1)
        self.assertEqual(page["items"][0]["approval_id"], 2)
        self.assertEqual(self.call("repair", "history", "--offset", 1)["items"][0]["approval_id"], 1)
        self.call("repair", "history", "--id", 3, error="workspace_error")
        self.call("ontology", "create", "other")
        self.assertEqual(self.call("repair", "history", workspace="other")["items"], [])
        self.call("repair", "review", "-", data=mixed, workspace="other", error="invalid_data")

    def test_reject_only_requires_confirmation_and_records_no_activation(self):
        draft = self.choose(self.cycle())
        item = draft["items"][0]["item_id"]
        rejected = self.choose(draft, "--reject", item)
        before = self.call("ontology", "history")
        self.assertEqual(rejected["state"], "review_only")
        self.assertIsNone(rejected["impact"])
        receipt = self.confirm(rejected)
        self.assertFalse(receipt["changed"])
        self.assertEqual(receipt["state"], "recorded")
        self.assertEqual(self.call("ontology", "history"), before)
        self.assertEqual(self.call("repair", "history", "--id", 1)["counts"]["reject"], 1)
        with self.assertRaises(WorkspaceError):
            self.confirm(rejected)
        self.call("repair", "review", "-", data=draft, error="workspace_error")
        (self.root / "log.jsonl").write_text("")
        resumed = self.call("repair", "resume", 1)
        self.assertEqual(len(resumed["unavailable"]), 2)
        self.assertFalse(resumed["items"])

    def test_terminal_requires_the_selected_batch_and_distinguishes_record_only(self):
        draft = self.choose(self.cycle())
        a, b, c = [i["item_id"] for i in draft["items"]]
        mixed = self.choose(draft, "--accept", a, "--reject", b)

        def terminal(doc, reply):
            path = self.home / "selection.json"
            path.write_text(json.dumps(doc))
            stdin, err, out = StringIO(reply + "\n"), StringIO(), StringIO()
            stdin.isatty = err.isatty = lambda: True
            with patch("sys.stdin", stdin), redirect_stderr(err), redirect_stdout(out):
                code = main(["repair", "apply", str(path), "--workspace", "demo", "--source-root",
                             str(self.root), "--reviewer", "local reviewer", "--json"])
            for item in doc["items"]:
                self.assertIn(f'{item["choice"]} {item["item_id"]}', err.getvalue())
            self.assertIn("local reviewer", err.getvalue())
            return code, out.getvalue()

        self.assertEqual(terminal(mixed, "apply " + mixed["original_proposal_id"][:12]), (3, ""))
        self.assertEqual(self.call("repair", "history")["items"], [])
        code, output = terminal(mixed, "apply " + mixed["proposal_id"][:12])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(output)["snapshot_id"], mixed["impact"]["snapshot_id"])
        self.assertEqual(self.call("repair", "history", "--id", 1)["reviewer"], "local reviewer")
        rejected = self.choose(self.call("repair", "resume", 1), "--reject", c)
        short_id = rejected["proposal_id"][:12]
        self.assertEqual(terminal(rejected, "apply " + short_id), (3, ""))
        code, output = terminal(rejected, "record " + short_id)
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(output)["state"], "recorded")
        self.assertEqual(self.call("repair", "history", "--id", 2)["snapshot_id"], mixed["impact"]["snapshot_id"])

    def test_intervening_rejection_invalidates_a_checked_selection_at_commit(self):
        draft = self.choose(self.cycle())
        item = draft["items"][0]["item_id"]
        accepted = self.choose(draft, "--accept", item)
        checked = self.call("repair", "review", "-", data=accepted)
        self.confirm(self.choose(draft, "--reject", item))
        with self.assertRaisesRegex(WorkspaceError, "history changed"):
            Ontology("demo").commit_repair(checked, self.root, "another reviewer")
        self.assertEqual(self.call("ontology", "show")["snapshot_id"], draft["base_snapshot_id"])
        self.assertEqual(len(self.call("repair", "history")["items"]), 1)

    def test_whole_proposal_cannot_bypass_a_confirmed_partial_review(self):
        full = self.cycle()
        draft = self.choose(full)
        rejected = draft["items"][0]["item_id"]
        self.confirm(self.choose(draft, "--reject", rejected))
        with self.assertRaisesRegex(WorkspaceError, "confirmed review"):
            self.confirm(full)
        self.assertEqual(self.call("ontology", "show")["snapshot_id"], full["base_snapshot_id"])
        pending = self.call("repair", "resume", 1)
        self.assertNotIn(rejected, [i["item_id"] for i in pending["items"]])
        self.assertEqual(len(pending["items"]), 2)
        self.assertEqual(len(self.call("repair", "history")["items"]), 1)

    def test_two_fields_on_same_fact_and_duplicate_rule_references(self):
        name_check = decision("named", {"property": "name"})
        name_check["policy"]["rules"][0]["require"]["value"] = "alpha"
        self.setup_notes(name_check, decision("first", {"property": "open"}),
                         decision("second", {"property": "open"}), count=1)
        full = self.raw(note("0", open=False), note("0", name="alpha"))
        draft = self.choose(full)
        flags = {i["property"]: i for i in draft["items"]}
        self.assertEqual(len(draft["items"]), 2)
        self.assertEqual(len(flags["open"]["triggers"]), 2)
        mixed = self.choose(draft, "--reject", flags["name"]["item_id"], "--accept", flags["open"]["item_id"])
        fact, = mixed["changes"]["facts"]
        self.assertEqual(fact["properties"], {"open": False})
        self.assertEqual([c["locator"] for c in fact["evidence"]], ["L1"])
        self.assertEqual(mixed["impact"]["summary"]["after"]["failed"], 2)
        self.confirm(mixed)
        self.assertEqual(self.call("facts", "get", "--type", "Note", "--id", "0")["items"][0]["properties"],
                         {"open": False})

    def test_rejected_record_citation_cannot_be_smuggled_in_by_a_field(self):
        name_check = decision("named", {"property": "name"})
        name_check["policy"]["rules"][0]["require"]["value"] = "alpha"
        self.setup_notes(name_check, decision("is-open", {"property": "open"}), facts=[note("0", name="alpha")])
        draft = self.choose(self.raw(note("0", name="alpha", open=True)))
        ids = {i["action"]: i["item_id"] for i in draft["items"]}
        self.choose(draft, "--reject", ids["cite_record"], "--accept", ids["set_property"], error="invalid_data")
        only = self.choose(draft, "--accept", ids["cite_record"])
        self.assertEqual(only["changes"]["facts"][0]["properties"], {"name": "alpha"})

    def test_editing_identifiers_reasons_or_impact_invalidates_review(self):
        draft = self.choose(self.cycle())
        item = draft["items"][0]["item_id"]
        self.choose(draft, "--reject", item, "--accept", item, error="invalid_data")
        self.choose(draft, "--accept", "0" * 64, error="invalid_data")
        self.choose(draft, "--accept", item[:10], error="invalid_data")
        path = self.home / "batch.json"
        for body in [{"choice": "accept"}, [{"item_id": item, "choice": "maybe"}],
                     [{"item_id": item, "choice": "accept", "value": True}]]:
            path.write_text(json.dumps(body))
            self.choose(draft, "--choices", path, error="invalid_data")
        selected = self.choose(draft, "--accept", item)
        with self.assertRaises(ApprovalRequired):
            apply_reviewed(Ontology("demo"), self.root, selected, approved_id=draft["proposal_id"])
        for key, value in (("reason", "modified"), ("choice", "reject"), ("triggers", [])):
            tampered = deepcopy(selected)
            tampered["items"][0][key] = value
            with self.assertRaises(WorkspaceError):
                self.confirm(tampered)
        with self.assertRaises(WorkspaceError):
            self.confirm({**selected, "impact": {}})
        (self.root / "log.jsonl").write_text("")
        with self.assertRaises(ValueError):
            self.confirm(selected)
        self.assertEqual(self.call("repair", "history")["items"], [])

    def test_log_failure_rolls_back_rows_snapshot_and_active_pointer(self):
        draft = self.choose(self.cycle())
        mixed = self.choose(draft, "--accept", draft["items"][0]["item_id"])
        before = self.call("ontology", "history")
        with patch("p2o.ontology.repair_log.append", side_effect=sqlite3.OperationalError("write failed")):
            with self.assertRaises(sqlite3.OperationalError):
                self.confirm(mixed)
        self.assertEqual(self.call("ontology", "history"), before)
        self.call("ontology", "show", "--snapshot-id", mixed["impact"]["snapshot_id"], error="snapshot_unavailable")
        self.assertEqual(self.call("repair", "history")["items"], [])

    def test_rollback_keeps_receipt_and_invalidates_old_selection(self):
        draft = self.choose(self.cycle())
        chosen = self.choose(draft, "--accept", draft["items"][0]["item_id"])
        saved = self.confirm(chosen)
        self.call("ontology", "rollback", "--revision", draft["base_revision"], "--expect-revision", saved["revision"])
        self.assertEqual(self.call("ontology", "show")["snapshot_id"], draft["base_snapshot_id"])
        self.assertEqual(self.call("repair", "history", "--id", 1)["snapshot_id"], saved["snapshot_id"])
        self.call("repair", "review", "-", data=chosen, error="workspace_error")
        fresh = self.choose(self.propose('--records', 'log.jsonl'))
        self.assertNotEqual(fresh["proposal_id"], draft["proposal_id"])


class DiagnosisTests(RepairFixture):
    def diagnose(self, doc, *args, **kwargs):
        return self.call("repair", "diagnose", "-", *args, data=doc, **kwargs)

    def select(self, doc, *args):
        return self.call("repair", "select", "-", *args, data=doc)

    def test_source_scope_and_explicit_link_are_different_findings(self):
        self.project(rejected=True)
        (self.root / "brief.md").write_text("Discuss release V1 next week.")
        before = self.database.read_bytes()
        missing = self.call("repair", "diagnose", "--at", AT)
        issue, = missing["findings"]
        self.assertEqual((issue["category"], issue["confidence"]), ("missing_source", "scope_only"))
        self.assertTrue(issue["source_check"]["mentions"])
        doc = self.propose("--records", "review-log.jsonl")
        report = self.diagnose(doc)
        self.assertEqual(report, self.call("repair", "diagnose", "--at", AT, "--records", "review-log.jsonl"))
        self.assertEqual(report["summary"]["by_category"], {"missing_relation": 1})
        self.assertEqual(report["findings"][0]["candidates"][0]["evidence"][0]["locator"], "L1")
        trial, = self.diagnose(self.select(doc))["trials"]
        self.assertEqual(trial["affected"][0]["after"], "failed")
        self.assertEqual(trial["new_findings"], [])
        self.assertEqual(self.database.read_bytes(), before)

    def test_binding_probe_requires_compatible_value_corroborated_by_source(self):
        rule = decision("named", {"property": "name"})
        rule["bindings"] = {"open": {"property": "unused"}}
        rule["policy"]["rules"][0]["require"] = {"field": "open", "op": "eq", "value": True}
        self.call("ontology", "apply", "-", data={
            "schema": {"object_types": [{"name": "Note", "properties": [
                {"name": key, "type": "boolean"} for key in ("open", "unused")]}]},
            "facts": [note("0", open=False), note("1", open=True), note("2", open=False), note("3")],
            "decisions": [rule]})
        doc = self.raw(note("0", open=False), note("1", open=False), note("3", unused=True))
        before = self.database.read_bytes()
        report = self.diagnose(doc)
        by_id = {r["subject_id"]: r for r in report["findings"]}
        self.assertEqual(by_id["0"]["category"], "field_binding")
        self.assertEqual(by_id["0"]["confidence"], "review")
        self.assertEqual(by_id["0"]["alternative"]["property"], "open")
        self.assertEqual(by_id["0"]["status"], "unknown")
        self.assertEqual(by_id["0"]["probe"]["status"], "failed")
        self.assertNotIn("alternative", by_id["1"])
        self.assertEqual(by_id["1"]["code"], "conflicting_alternative")
        self.assertNotIn("alternative", by_id["2"])
        self.assertEqual(by_id["3"]["code"], "source_value_not_loaded")
        self.assertEqual(self.database.read_bytes(), before)

    def test_each_pending_link_is_probed_on_accepted_baseline_without_siblings(self):
        self.setup_notes(decision("incoming", {"path": [{"link": "CITES", "direction": "in"}], "select": "exists"}),
                         decision("one", {"path": [{"link": "CITES"}], "property": "open"}),
                         facts=[note(str(i), open=i != 3) for i in range(5)])
        doc = self.raw(edge("a", "0", "1"), edge("b", "0", "2"), edge("c", "0", "3"), edge("d", "0", "4"))
        draft = self.select(doc)
        ids = {i["record"]["id"]: i["item_id"] for i in draft["items"]}
        mixed = self.select(draft, "--accept", ids["a"], "--reject", ids["d"])
        before = self.database.read_bytes()
        report = self.diagnose(mixed)
        self.assertEqual(report["selection"]["snapshot_id"], mixed["impact"]["snapshot_id"])
        self.assertEqual({t["item_id"] for t in report["trials"]}, {ids["b"], ids["c"]})
        for trial in report["trials"]:
            expected = self.select(mixed, "--accept", trial["item_id"])
            self.assertEqual(trial["snapshot_id"], expected["impact"]["snapshot_id"])
            self.assertEqual(trial["summary"]["before"], mixed["impact"]["summary"]["after"])
            self.assertEqual(trial["summary"]["after"], expected["impact"]["summary"]["after"])
            issue, = [f for f in trial["new_findings"] if f["code"] == "single_path_assumption"]
            self.assertEqual((issue["category"], issue["confidence"]), ("rule_design", "review"))
            self.assertEqual(issue["link_citation_checks"], {"verified": 2})
            self.assertEqual((issue["paths"], issue["distinct_targets"]), (2, 2))
            diverges = trial["item_id"] == ids["c"]
            self.assertEqual(issue["distinct_values"], 2 if diverges else 1)
            self.assertEqual(issue["rule_outcomes_differ"], diverges)
            self.assertEqual(issue["path_status_counts"], {"passed": 1, "failed": 1} if diverges else {"passed": 2})
        self.assertEqual(self.diagnose(mixed, "--item", ids["b"])["selection"]["untested_item_ids"], [ids["c"]])
        self.diagnose(mixed, "--item", ids["d"], error="invalid_data")
        self.diagnose(mixed, "--item", ids["a"], error="invalid_data")
        self.diagnose(mixed, "--item", ids["b"], "--item", ids["b"], error="invalid_data")
        self.assertEqual(self.database.read_bytes(), before)

    def test_parallel_links_count_paths_separately_even_with_one_target(self):
        citation = {"source": "x.md", "locator": "L1", "sha256": sha256(b"claim").hexdigest()}
        self.setup_notes(decision("one", {"path": [{"link": "CITES"}], "property": "open"}),
                         facts=[note("0"), dict(note("1", open=True), evidence=[citation])],
                         relations=[dict(edge(key, "0", "1"), evidence=[citation]) for key in ("a", "b")])
        path = self.root / "x.md"
        path.write_text("claim")
        issue, = self.call("repair", "diagnose", "--decision", "one", "--id", "0")["findings"]
        self.assertEqual((issue["paths"], issue["distinct_targets"], issue["distinct_values"]), (2, 1, 1))
        path.write_text("edited")
        issue, = self.call("repair", "diagnose", "--decision", "one", "--id", "0")["findings"]
        self.assertEqual((issue["category"], issue["code"]), ("inconclusive", "stale_path_evidence"))
        path.unlink()
        issue, = self.call("repair", "diagnose", "--decision", "one", "--id", "0")["findings"]
        self.assertEqual(issue["code"], "unverified_path_evidence")

    def test_missing_value_on_one_path_does_not_prove_bad_policy(self):
        self.setup_notes(decision("one", {"path": [{"link": "CITES"}], "property": "open"}),
                         facts=[note("0"), note("1", open=True), note("2")],
                         relations=[dict(edge(k, "0", k), evidence=[{"source": "test", "locator": "L1"}])
                                    for k in ("1", "2")])
        report = self.call("repair", "diagnose", "--decision", "one", "--id", "0")
        issue, = [x for x in report["findings"] if x["code"] == "incomplete_paths"]
        self.assertEqual((issue["category"], issue["complete_paths"]), ("inconclusive", 1))
        self.assertNotIn("rule_design", report["summary"]["by_category"])

    def test_all_conditions_skipped_differs_from_a_known_failure(self):
        rule = decision("conditional", {"property": "open"})
        rule["policy"]["rules"][0]["when"] = {"field": "v", "op": "eq", "value": False}
        self.setup_notes(rule, facts=[dict(note(k, open=k == "0"), evidence=[{"source": "log", "locator": "L1"}])
                                     for k in ("0", "1")])
        report = self.call("repair", "diagnose")
        self.assertEqual(report["audited"], 2)
        issue, = report["findings"]
        self.assertEqual((issue["subject_id"], issue["code"]), ("0", "no_applicable_rules"))

    def test_diagnosis_never_trusts_edited_documents_or_old_sources(self):
        self.setup_notes()
        full = self.raw(edge("a", "0", "1"))
        draft = self.select(full)
        tampered = deepcopy(draft)
        tampered["items"][0]["target_id"] = "2"
        self.diagnose(tampered, error="workspace_error")
        self.diagnose(draft, "--records", "log.jsonl", error="invalid_request")
        self.diagnose(draft, "--limit", 0, error="invalid_request")
        self.diagnose(draft, "--item", "missing", error="invalid_data")
        self.call("ontology", "create", "elsewhere")
        self.diagnose(draft, workspace="elsewhere", error="invalid_data")
        self.raw(edge("a", "0", "2"))
        self.diagnose(full, error="workspace_error")
        self.diagnose(draft, error="invalid_data")
        self.assertEqual(self.call("repair", "history")["items"], [])

    def test_pagination_and_trial_limit_disclose_omitted_work(self):
        self.setup_notes(count=10)
        full = self.raw(*(edge(str(i), str(i), "9") for i in range(9)))
        draft = self.select(full)
        report = self.diagnose(draft, "--limit", 4)
        self.assertEqual(report["next_offset"], 4)
        self.assertEqual(report["summary"]["total_gaps"], 10)
        self.assertEqual(len(report["trials"]), 8)
        remaining, = report["selection"]["untested_item_ids"]
        last = self.diagnose(draft, "--offset", 4, "--limit", 6, "--item", remaining)
        self.assertIsNone(last["next_offset"])
        self.assertEqual(last["trials"][0]["item_id"], remaining)
        self.assertEqual(len({x["subject_id"] for x in report["findings"] + last["findings"]}), 10)

    def test_dependency_and_conflicting_values_stay_unresolved(self):
        named = decision("named", {"property": "name"})
        named["policy"]["rules"][0]["require"]["value"] = "a"
        self.setup_notes(named, decision("open", {"property": "open"}), facts=[note("0", name="a")])
        draft = self.select(self.raw(note("0", name="a", open=True)))
        trials = self.diagnose(draft)["trials"]
        self.assertEqual({t["action"]: t["state"] for t in trials},
                         {"cite_record": "previewed", "set_property": "blocked"})
        conflict = self.diagnose(self.raw(note("0", open=True), note("0", open=False)))
        self.assertIn("conflicting_value", [i["code"] for i in conflict["findings"]
                                            if i["category"] == "inconclusive"])
