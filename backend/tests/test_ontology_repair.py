"""Repair only explicit, reviewed claims. The CLI and the installed wheel use the same service."""

from contextlib import redirect_stderr, redirect_stdout
from hashlib import sha256
from io import StringIO
import json
import os
from pathlib import Path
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


class RepairTests(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, P2O_HOME=str(self.home)))
        self.root = self.home / "docs"
        self.root.mkdir()
        self.database = Workspace("demo").path
        self.call("ontology", "create", "demo")

    def call(self, *args, data=None, error=None):
        out, err = StringIO(), StringIO()
        opts = list(map(str, args))
        if opts[:2] != ["ontology", "create"]:
            opts.extend(["--workspace", "demo"])
        if opts[0] == "repair":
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
