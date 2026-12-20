"""Black-box discovery must work before an agent knows the vocabulary or any routes."""

from contextlib import closing, redirect_stderr, redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from p2o.cli import main
from p2o.workspace import Workspace


DEMO = Path(__file__).resolve().parents[2] / "sample-data" / "project-records"
PROJECT = ("--type", "Project", "--id", "P1")
ACCEPTANCE = ("--to-type", "Acceptance", "--to-id", "A1")


class ExplorationTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, P2O_HOME=self.enterContext(TemporaryDirectory())))
        self.cli("ontology", "create", "pilot", "--schema", DEMO / "schema.json")
        for kind in ("facts", "relations"):
            self.cli(kind, "import", DEMO / f"{kind}.jsonl", "--workspace", "pilot", "--source-root", DEMO)
        self.applied = self.cli("ontology", "apply", DEMO / "decisions.json", "--workspace", "pilot")

    def cli(self, *args, data=None, error=None):
        args = list(map(str, args))
        if "--json" not in args:
            args.append("--json")
        out, err = StringIO(), StringIO()
        with patch("sys.stdin", StringIO(json.dumps(data))), redirect_stdout(out), redirect_stderr(err):
            status = main(args)
        if error:
            self.assertNotEqual(status, 0)
            self.assertEqual(out.getvalue(), "")
            self.assertEqual(json.loads(err.getvalue())["error"]["code"], error, err.getvalue())
            return
        self.assertEqual(status, 0, err.getvalue())
        self.assertEqual(err.getvalue(), "")
        return json.loads(out.getvalue())

    def explore(self, *args, workspace="pilot", **kw):
        return self.cli("explore", *args, "--workspace", workspace, **kw)

    def follow(self, response, prefix, *filters):
        argv = next(a for a in response["next_commands"] if a[:len(prefix)] == prefix and set(filters) <= set(a))
        self.assertIn("--snapshot-id=" + response["snapshot_id"], argv)
        self.assertIn("--json", argv)
        return self.cli(*argv[1:])

    def test_workspace_alone_leads_to_rules_subject_and_pinned_check(self):
        db = Workspace("pilot").path
        before = db.read_bytes()
        overview = self.explore("overview")
        self.assertEqual(overview["schema_version"], "p2o.explore.v1")
        self.assertEqual(sum(t["count"] for t in overview["object_types"]), 6)
        self.assertEqual(sum(t["count"] for t in overview["link_types"]), 4)
        rules = self.follow(overview, ["p2o", "explore", "rules"])
        d = rules["items"][0]
        self.assertEqual(d["rule_ids"], ["has_owner", "has_release", "acceptance"])
        self.assertEqual(d["definition"]["bindings"]["accepted"]["path"][-1]["direction"], "in")
        focus = self.follow(rules, ["p2o", "explore", "neighbors"])
        self.assertEqual(focus["focus"]["type"], d["subject_type"])
        verdict = self.follow(focus, ["p2o", "check", "ontology"])["decisions"][0]
        self.assertEqual(verdict["status"], "passed")
        self.assertEqual(verdict["snapshot_id"], overview["snapshot_id"])
        self.assertEqual(db.read_bytes(), before)

    def test_shortest_path_preserves_reverse_claim_and_citations(self):
        path = self.explore("path", *PROJECT, *ACCEPTANCE, "--max-hops", 3)
        self.assertEqual((path["status"], path["hops"]), ("found", 3))
        self.assertEqual([x["id"] for x in path["objects"]], ["P1", "D1", "V1", "A1"])
        self.assertEqual([(x["direction"], x["relation"]["id"]) for x in path["steps"]],
                         [("out", "R2"), ("out", "R3"), ("in", "R4")])
        last = path["steps"][-1]["relation"]
        self.assertEqual((last["source_type"], last["source_id"], last["target_type"], last["target_id"]),
                         ("Acceptance", "A1", "Release", "V1"))
        self.assertEqual(len(last["evidence"][0]["sha256"]), 64)
        self.assertEqual(last["evidence"][0]["locator"], "L7")
        for flag, value in [("--direction", "out"), ("--link", "DELIVERS")]:
            self.assertEqual(self.explore("path", *PROJECT, *ACCEPTANCE, flag, value)["status"], "unreachable")
        self.assertEqual(self.explore("path", *PROJECT, "--to-type", "Person", "--to-id", "U2")["status"],
                         "unreachable")
        same = self.explore("path", *PROJECT, "--to-type", "Project", "--to-id", "P1")
        self.assertEqual((same["hops"], same["steps"], len(same["objects"])), (0, [], 1))

    def test_search_budget_is_not_a_negative_result(self):
        path = self.explore("path", *PROJECT, *ACCEPTANCE, "--max-hops", 2)
        self.assertEqual((path["status"], path["limit_reason"], path["hops"]),
                         ("limit_reached", "max_hops", None))
        with patch("p2o.ontology.explore.MAX_EDGE_VISITS", 1):
            path = self.explore("path", *PROJECT, *ACCEPTANCE)
            self.assertEqual((path["status"], path["limit_reason"], path["edge_visits"]),
                             ("limit_reached", "edge_visits", 1))

    def test_connected_records_can_still_fail_the_policy(self):
        original = self.explore("path", *PROJECT, *ACCEPTANCE)
        self.cli("ontology", "apply", DEMO / "rejected.json", "--workspace", "pilot",
                 "--expect-revision", original["revision"], "--source-root", DEMO)
        rejected = self.explore("path", *PROJECT, *ACCEPTANCE)
        for path in (original, rejected):
            self.assertEqual([s["relation"]["id"] for s in path["steps"]], ["R2", "R3", "R4"])
        self.assertEqual(original["steps"][-1]["relation"]["evidence"][0]["source"], "brief.md")
        self.assertEqual(rejected["steps"][-1]["relation"]["evidence"][0]["source"], "reassessment.md")
        self.assertNotEqual(original["snapshot_id"], rejected["snapshot_id"])
        for path, status in [(original, "passed"), (rejected, "failed")]:
            focus = self.follow(path, ["p2o", "explore", "neighbors"], "--type=Project")
            next_hop = self.follow(focus, ["p2o", "explore", "neighbors"], "--type=Deliverable")
            self.assertEqual(next_hop["focus"], path["objects"][1])
            result = self.follow(focus, ["p2o", "check", "ontology"])
            self.assertEqual(result["decisions"][0]["status"], status)

    def test_search_by_value_relation_and_rule(self):
        hit = self.explore("search", "HARBOR")
        self.assertEqual(self.follow(hit, ["p2o", "explore", "neighbors"])["focus"]["id"], "P1")
        incoming = self.explore("neighbors", "--type", "Release", "--id", "V1", "--direction", "in",
                                "--link", "REVIEWS")
        self.assertEqual([r["object"]["id"] for r in incoming["items"]], ["A1"])
        self.assertFalse(any(a[1] == "check" for a in incoming["next_commands"]))
        edge = self.explore("search", "reviews", "--kind", "relation")["items"][0]["record"]
        self.assertEqual((edge["type"], edge["target_type"]), ("REVIEWS", "Release"))
        rules = self.explore("search", "has_owner", "--kind", "decision")
        detail = self.follow(rules, ["p2o", "explore", "rules"])
        self.assertEqual(detail["items"][0]["name"], "delivery-ready")
        self.assertEqual(self.explore("search", "absent")["items"], [])

    def test_rule_dependencies_include_nested_guards_and_exclude_unused_bindings(self):
        d = json.loads((DEMO / "decisions.json").read_text())["decisions"][0]
        d["policy"]["rules"] = [{"id": "guarded", "when": {"not": {"field": "owner", "op": "eq", "value": False}},
                                 "require": {"any": [{"all": [{"field": "released", "op": "eq", "value": True}]}]}}]
        self.cli("ontology", "apply", "-", "--workspace", "pilot", "--expect-revision", self.applied["revision"],
                 data={"decisions": [d]})
        detail = self.explore("rules", "--type", "Person", "--link", "OWNED_BY")["items"][0]
        self.assertEqual(detail["matched_rules"][0]["fields"], ["owner", "released"])
        self.assertEqual(self.explore("rules", "--type", "Acceptance")["items"], [])
        self.assertEqual(self.explore("rules", "--link", "REVIEWS")["items"], [])

    def test_pins_survive_change_and_cannot_cross_workspaces(self):
        first = self.explore("neighbors", *PROJECT)
        self.cli("ontology", "apply", DEMO / "missing-review.json", "--workspace", "pilot",
                 "--expect-revision", first["revision"])
        self.assertEqual(self.explore("path", *PROJECT, *ACCEPTANCE)["status"], "unreachable")
        current = self.explore("neighbors", *PROJECT)
        self.assertEqual(self.follow(current, ["p2o", "check", "ontology"])["decisions"][0]["status"], "unknown")
        self.assertEqual(self.follow(first, ["p2o", "check", "ontology"])["decisions"][0]["status"], "passed")
        self.assertEqual(self.explore("path", *PROJECT, *ACCEPTANCE,
                                      "--snapshot-id", first["snapshot_id"])["hops"], 3)
        deps = self.explore("rules", "--type", "Acceptance")["items"][0]["matched_rules"]
        self.assertEqual([d["rule_id"] for d in deps], ["acceptance"])
        self.cli("ontology", "create", "empty")
        overview = self.explore("overview", workspace="empty")
        self.assertEqual((overview["object_types"], overview["decisions"], overview["next_commands"]), ([], [], []))
        self.explore("overview", "--snapshot-id", first["snapshot_id"], workspace="empty", error="snapshot_unavailable")

    def test_parallel_cycle_loop_typed_identity_and_pagination(self):
        self.cli("ontology", "create", "graph")
        name = "--甲 乙"

        def edge(ident, start, end, kind="NEXT"):
            return dict(type=kind, id=ident, source_id=start, target_id=end,
                        evidence=[{"source": "example", "locator": ident}])

        self.cli("ontology", "apply", "-", "--workspace", "graph", data={
            "schema": {"object_types": [{"name": "A"}, {"name": "B"}, {"name": "Empty"}],
                       "link_types": [dict(name="NEXT", source_type="A", target_type="A"),
                                      dict(name="IS", source_type="A", target_type="B")]},
            "facts": [dict(type="A", id=i) for i in (name, "y", "z")] + [dict(type="B", id=name)],
            "relations": [edge("loop", name, name), edge("b", name, "y"), edge("a", name, "y"),
                          edge("c", "y", "z"), edge("d", "z", name), edge("e", "y", name, "IS")],
        })

        def query(*args):
            return self.explore(*args, workspace="graph")

        overview = query("overview")
        self.assertEqual(overview["object_types"][-1]["count"], 0)
        self.assertEqual(query("rules")["items"], [])
        search = query("search", "甲", "--kind", "object", "--limit", 1)
        self.assertEqual(search["next_offset"], 1)
        focus = self.follow(search, ["p2o", "explore", "neighbors"])
        self.assertEqual(focus["focus"]["id"], name)
        self.assertEqual(len(focus["items"]), 4)
        key = ("--type", "A", "--id=" + name)
        page = query("neighbors", *key, "--limit", 2)
        rest = query("neighbors", *key, "--offset", page["next_offset"], "--snapshot-id", page["snapshot_id"])
        self.assertEqual(page["items"] + rest["items"], focus["items"])
        self.assertIsNone(rest["next_offset"])
        path = query("path", *key, "--to-type", "B", "--to-id=" + name)
        self.assertEqual([x["relation"]["id"] for x in path["steps"]], ["a", "e"])
        self.assertEqual(query("path", *key, "--to-type", "A", "--to-id", "z")["hops"], 1)
        reverse = query("path", *key, "--to-type", "A", "--to-id", "y", "--direction", "in")
        self.assertEqual(reverse["hops"], 2)

    def test_invalid_requests_and_integrity_fail_closed(self):
        for options in [("search", " "), ("search", "x", "--limit", 0), ("rules", "--offset", -1),
                        ("neighbors", *PROJECT, "--direction", "up"), ("path", *PROJECT),
                        ("path", *PROJECT, *ACCEPTANCE, "--max-hops", 33), ("rules", "--decision", "bad"),
                        ("overview", "--workspace", "another")]:
            self.explore(*options, error="invalid_request")
        self.explore("neighbors", *PROJECT, "--link", "ABSENT", error="invalid_data")
        self.explore("path", *PROJECT, "--to-type", "Person", "--to-id", "0", error="subject_not_found")
        with closing(sqlite3.connect(Workspace("pilot").path)) as db, db:
            db.execute("DELETE FROM ontology_relations WHERE id='R4'")
        self.explore("overview", error="workspace_error")
        self.explore("path", *PROJECT, *ACCEPTANCE, error="workspace_error")
