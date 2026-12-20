"""Exercise the public CLI with fresh SQLite connections and no domain adapter."""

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


SAMPLES = Path(__file__).resolve().parents[2] / "sample-data"
DEMO = SAMPLES / "project-records"
SCHEMA = json.loads((DEMO / "schema.json").read_text(encoding="utf-8"))


def records(filename):
    return [json.loads(line) for line in (DEMO / filename).read_text(encoding="utf-8").splitlines()]


FACTS = records("facts.jsonl")
EDGES = records("relations.jsonl")
PILOT = dict(schema=SCHEMA, facts=FACTS, relations=EDGES)


class OntologyCliTests(unittest.TestCase):
    def setUp(self):
        home = self.enterContext(TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, P2O_HOME=home))
        self.root = Path(home)

    def cli(self, *args, workspace="pilot", data=None, fail=None):
        args = list(map(str, args))
        if workspace:
            args.extend(["--workspace", workspace])
        out, err = StringIO(), StringIO()
        source = data if isinstance(data, str) else json.dumps(data)
        with redirect_stdout(out), redirect_stderr(err), patch("sys.stdin", StringIO(source)):
            code = main([*args, "--json"])
        if fail:
            self.assertNotEqual(code, 0, out.getvalue())
            self.assertEqual(out.getvalue(), "")
            error = json.loads(err.getvalue())["error"]
            self.assertIn(fail, error["code"] + " " + error["message"])
            return error
        self.assertEqual(code, 0, err.getvalue())
        self.assertEqual(err.getvalue(), "")
        return json.loads(out.getvalue())

    def create(self, name="pilot"):
        return self.cli("ontology", "create", name, workspace=None)

    def pilot(self):
        self.create()
        return self.cli("ontology", "apply", "-", data=PILOT)

    def test_standalone_schema_records_and_directional_queries(self):
        description = self.cli("ontology", "describe", workspace=None)
        self.assertIn("schema", description["properties"])
        self.assertEqual(description["properties"]["schema"]["$ref"], "#/$defs/Schema")
        self.assertIn("evidence", description["$defs"]["Relation"]["required"])
        self.create()
        self.cli("schema", "apply", "-", data=SCHEMA)
        self.assertEqual(self.cli("schema", "show")["schema"], SCHEMA)
        self.cli("facts", "import", DEMO / "facts.jsonl", "--source-root", DEMO)
        result = self.cli("relations", "import", DEMO / "relations.jsonl", "--source-root", DEMO)
        self.assertEqual((result["facts"], result["relations"]), (6, 4))
        self.assertEqual(self.cli("validate", "--source-root", DEMO)["sources"], {"pinned": 10, "checked": 10})
        owners = self.cli("relations", "list", "--source-id", "P1", "--type", "OWNED_BY",
                          "--where", '{"since":"2026-03-01"}')["items"]
        self.assertEqual([r["target_id"] for r in owners], ["U1"])
        self.assertEqual(self.cli("relations", "get", "--type", "OWNED_BY", "--id", "R1")["items"], owners)
        self.assertEqual(self.cli("relations", "list", "--target-type", "Person", "--target-id", "U2")["items"], [])
        self.assertEqual(self.cli("facts", "get", "--type", "Person", "--id", "U1")["items"][0]["properties"],
                         {"name": "Alex Chen"})
        path = Workspace("pilot").path
        with closing(sqlite3.connect(path)) as db:
            self.assertEqual(db.execute("PRAGMA foreign_key_check").fetchall(), [])
            self.assertEqual(db.execute("SELECT count(*) FROM ontology_relations").fetchone()[0], 4)

    def test_preview_retry_export_and_isolation(self):
        empty = self.create()
        proposal = self.cli("ontology", "apply", "-", "--dry-run", data=PILOT)
        self.assertEqual(proposal["base_revision"], empty["revision"])
        self.assertEqual(proposal["relation_review"]["total"], 4)
        self.assertIsNone(proposal["relation_review"]["items"][0]["before"])
        self.assertEqual(self.cli("ontology", "show"), empty)
        self.assertEqual(len(self.cli("ontology", "history")["activations"]), 1)
        active = self.cli("ontology", "apply", "-", "--expect-revision", proposal["base_revision"],
                          "--expect-snapshot", proposal["snapshot_id"], data=PILOT)
        self.assertEqual(active["revision"], proposal["revision"])
        retry = self.cli("ontology", "apply", "-", data={**PILOT, "facts": FACTS[::-1]})
        self.assertFalse(retry["changed"])
        self.assertEqual(retry["changes"]["facts"]["unchanged"], 6)
        self.assertEqual(len(self.cli("ontology", "history")["activations"]), 2)
        self.create("other")
        self.cli("facts", "list", "--snapshot-id", active["snapshot_id"], workspace="other", fail="snapshot_unavailable")
        export = self.cli("ontology", "export")
        mirror = self.cli("ontology", "apply", "-", data=export, workspace="other")
        self.assertEqual(mirror["snapshot_id"], active["snapshot_id"])
        self.assertEqual(self.cli("ontology", "export", workspace="other"), export)

    def test_verifiable_lines_do_not_imply_semantic_support(self):
        self.pilot()
        candidate = {**EDGES[0], "target_id": "U2", "evidence": [{"source": "brief.md", "locator": "L8"}]}
        delta = {"relations": [candidate], "remove_relations": [{"type": "DELIVERS", "id": "R2"}]}
        dry_run = ("ontology", "apply", "-", "--source-root", DEMO, "--dry-run")
        report = self.cli(*dry_run, "--review-limit", 1, data=delta)["relation_review"]
        self.assertTrue(report["truncated"])
        self.assertEqual(report["total"], 2)
        self.assertFalse(report["semantics_checked"])
        item = report["items"][0]
        self.assertEqual((item["before"]["target_id"], item["after"]["target_id"]), ("U1", "U2"))
        self.assertEqual(item["after"]["evidence"][0]["locator"], "L8")
        full = self.cli(*dry_run, data=delta)["relation_review"]
        self.assertIsNone(full["items"][1]["after"])
        self.assertFalse(self.cli("relations", "list", "--target-id", "U2")["items"])
        self.cli("ontology", "apply", "-", "--review-limit", 2, data=delta, fail="invalid_request")

    def test_edits_preserve_old_snapshots_and_can_rollback(self):
        base = self.pilot()
        get = ("facts", "get", "--type", "Project", "--id", "P1")
        row = self.cli(*get)["items"][0]
        row["properties"]["name"] = "海港"
        preview = self.cli("facts", "import", "-", "--dry-run", data=row)
        self.assertTrue(preview["requires_revision"])
        self.assertEqual(preview["changes"]["facts"]["updated"], 1)
        self.cli("facts", "import", "-", data=row, fail="--expect-revision")
        edited = self.cli("facts", "import", "-", "--expect-revision", base["revision"], data=row)
        self.assertEqual(self.cli(*get)["items"][0], row)
        old = self.cli(*get, "--snapshot-id", base["snapshot_id"])["items"][0]
        self.assertEqual(old["properties"], FACTS[0]["properties"])
        self.cli("facts", "import", "-", "--expect-revision", base["revision"], data=old, fail="Stale")
        self.cli("ontology", "rollback", "--revision", base["revision"], "--expect-revision", "stale", fail="Stale")
        back = self.cli("ontology", "rollback", "--revision", base["revision"], "--expect-revision", edited["revision"])
        self.assertEqual(back["revision"], base["revision"])
        self.assertEqual(self.cli(*get)["items"][0], old)
        self.assertEqual(self.cli("ontology", "history")["activations"][0]["kind"], "rollback")

    def test_invalid_batch_never_activates_part_of_a_change(self):
        self.pilot()
        more = [dict(type="Person", id="extra", properties={"name": "New"})]
        before = self.cli("ontology", "history")
        for override, reason in [
            ({"evidence": []}, "evidence"), ({"evidence": [{"source": "brief.md"}]}, "locator"),
            ({"evidence": [{"source": "  ", "locator": "L5"}]}, "nonblank"),
            ({"target_id": "P1"}, "missing target Person"), ({"source_id": "U2"}, "missing source Project"),
            ({"target_id": "extra"}, "MANY_TO_ONE"), ({"properties": {"since": "2026-02-30"}}, "Expected date"),
            ({"type": "MAYBE"}, "Unknown relation"),
        ]:
            with self.subTest(reason=reason):
                edge = {**EDGES[0], "id": "R5", **override}
                self.cli("ontology", "apply", "-", data=dict(facts=more, relations=[edge]), fail=reason)
        self.cli("relations", "import", "-", data=dict(type="DELIVERS", id="R5", source_id="P1", target_id="D1"),
                 fail="evidence")
        self.assertEqual(before, self.cli("ontology", "history"))
        self.cli("facts", "get", "--type", "Person", "--id", "extra", fail="subject_not_found")

    def test_explicit_removals_and_schema_evolution(self):
        old = self.pilot()
        guard = ("--expect-revision", old["revision"])
        remove = {"remove_facts": [{"type": "Person", "id": "U1"}]}
        self.cli("ontology", "apply", "-", *guard, data=remove, fail="missing target")
        self.cli("ontology", "apply", "-", *guard, data=dict(remove, facts=[FACTS[1]]), fail="Duplicate")
        schema = self.cli("schema", "show")["schema"]
        schema["object_types"][0]["properties"].append({"name": "rank", "type": "integer", "required": True})
        self.cli("schema", "apply", "-", *guard, data=schema, fail="Missing required")
        change = dict(remove, remove_relations=[{"type": "OWNED_BY", "id": "R1"}], schema=schema,
                      facts=[{**FACTS[0], "properties": {**FACTS[0]["properties"], "rank": 1}}])
        self.cli("ontology", "apply", "-", data=change, fail="--expect-revision")
        result = self.cli("ontology", "apply", "-", *guard, data=change)
        self.assertEqual((result["facts"], result["relations"]), (5, 3))
        self.assertEqual(self.cli("validate", "--snapshot-id", old["snapshot_id"])["relations"], 4)

    def test_typed_identity_and_cardinality(self):
        base = self.pilot()
        self.cli("facts", "import", "-", data={**FACTS[0], "id": "U1"})
        self.assertEqual([r["type"] for r in self.cli("relations", "list", "--target-type", "Person")["items"]],
                         ["OWNED_BY"])
        self.assertFalse(self.cli("relations", "list", "--target-id", "U1", "--target-type", "Project")["items"])
        schema = self.cli("schema", "show")["schema"]
        schema["link_types"][0]["target_type"] = "Project"
        self.cli("schema", "apply", "-", "--dry-run", data=schema, fail="endpoint types")
        self.cli("relations", "import", "-", data={**EDGES[1], "id": "parallel"})
        schema = self.cli("schema", "show")["schema"]
        schema["link_types"][1]["cardinality"] = "ONE_TO_MANY"
        self.cli("schema", "apply", "-", "--dry-run", data=schema, fail="ONE_TO_MANY")
        self.assertEqual(self.cli("validate", "--snapshot-id", base["snapshot_id"])["status"], "valid")

    def test_new_domain_strict_types_property_filter_and_pagination(self):
        self.create()
        props = [
            dict(name="qty", type="integer"), dict(name="price", type="number"), dict(name="available", type="boolean"),
            dict(name="when", type="datetime"), dict(name="size", type="enum", enum_values=["M", "L"]),
        ]
        self.cli("schema", "apply", "-", data={"object_types": [dict(name="Sku", properties=props)]})
        valid = dict(qty=2, price=2.5, available=True, when="2026-03-01T01:01:03Z", size="M")
        obj = dict(type="Sku", id="sku-2", properties=valid)
        for bad in [dict(qty=True), dict(qty="2"), dict(price=False), dict(size="XL"), dict(foo=1),
                    dict(when="2026-01-01T00:00:00"), dict(available=1), dict(price=None)]:
            with self.subTest(bad=bad):
                self.cli("facts", "import", "-", data={**obj, "properties": {**valid, **bad}}, fail="invalid_data")
        self.cli("facts", "import", "-", data=[obj, {**obj, "id": "sku-1"}])
        query = ("facts", "list", "--type", "Sku", "--where", '{"size":"M","available":true}', "--limit", "1")
        page = self.cli(*query)
        self.assertEqual(page["items"][0]["id"], "sku-1")
        self.cli("facts", "import", "-", data={**obj, "id": "sku-0"})
        last = self.cli(*query, "--offset", page["next_offset"], "--snapshot-id", page["snapshot_id"])
        self.assertEqual(last["items"][0]["id"], "sku-2")
        self.assertIsNone(last["next_offset"])
        self.cli("facts", "list", "--where", '{"qty":1}', fail="invalid_request")
        self.cli("facts", "list", "--type", "Sku", "--where", '{"qty":true}', fail="invalid_data")
        self.cli("facts", "list", "--limit", "0", fail="invalid_request")

    def test_sources_are_opt_in_confined_and_pinned(self):
        self.create()
        docs = self.root / "docs"
        docs.mkdir()
        src = docs / "brief.md"
        src.write_text((DEMO / "brief.md").read_text(encoding="utf-8"), encoding="utf-8")
        options = ("--source-root", docs)
        draft = self.cli("ontology", "apply", "-", *options, "--dry-run", data=PILOT)
        src.write_text(src.read_text().replace("Alex", "Jean"), encoding="utf-8")
        self.cli("ontology", "apply", "-", *options, "--expect-snapshot", draft["snapshot_id"],
                 data=PILOT, fail="Candidate differs")
        self.assertEqual(self.cli("ontology", "show")["facts"], 0)
        src.write_text((DEMO / "brief.md").read_text(encoding="utf-8"), encoding="utf-8")
        self.cli("ontology", "apply", "-", *options, data=PILOT)
        self.assertEqual(self.cli("validate", *options)["sources"], {"checked": 10, "pinned": 10})
        export = self.cli("ontology", "export")
        self.assertEqual(len(export["facts"][0]["evidence"][0]["sha256"]), 64)
        src.write_text(src.read_text().replace("Alex", "Jean"), encoding="utf-8")
        self.cli("validate", *options, fail="Evidence changed")
        self.cli("ontology", "apply", "-", *options, data=export, fail="Evidence changed")
        self.assertEqual(self.cli("validate")["status"], "valid")

    def test_no_read_outside_root_or_empty_ranges(self):
        self.pilot()
        docs = self.root / "docs"
        docs.mkdir()
        (docs / "brief.md").write_text("one\n\ntwo\n", encoding="utf-8")
        outside = self.root / "outside.md"
        outside.write_text("outside\n", encoding="utf-8")
        (docs / "escape").symlink_to(outside)
        for source, line in [("../outside.md", "L1"), (str(outside), "L1"), ("escape", "L1"),
                             ("brief.md", "L0"), ("brief.md", "L2"), ("brief.md", "L3-L1"),
                             ("brief.md", "L1-L100"), ("brief.md", "page5")]:
            with self.subTest(source=source, line=line):
                row = {**FACTS[0], "id": "new", "evidence": [dict(source=source, locator=line)]}
                self.cli("facts", "import", "-", "--source-root", docs, data=row, fail="invalid_data")
        self.cli("facts", "import", "-", "--source-root", docs, data={**FACTS[0], "evidence": []}, fail="needs evidence")
        self.cli("facts", "import", "-", "--source-root", docs,
                 data={**FACTS[0], "id": "new", "evidence": [dict(source="brief.md", locator="L1-L3")]})

    def test_malformed_inputs_and_no_auto_create(self):
        self.cli("ontology", "create", "../bad", workspace=None, fail="invalid_request")
        self.cli("ontology", "apply", "-", data=PILOT, fail="workspace_error")
        self.assertFalse(Workspace("pilot").path.exists())
        self.create()
        self.cli("ontology", "create", "pilot", workspace=None, fail="already exists")
        for invalid in [{}, {"schema": None}, {"schema": dict(object_types=[dict(name="A")]*2)},
                        {"schema": dict(object_types=[], link_types=SCHEMA["link_types"])},
                        {"schema": {"object_types": [{"name": "A", "properties": [{"name": "x", "type": "enum"}]}]}},
                        {"facts": FACTS[:1]*2}, {"script": "test"}, '{"facts":[],"facts":[]}', '{"foo":NaN}']:
            self.cli("ontology", "apply", "-", data=invalid, fail="invalid_data")
        self.cli("facts", "import", "-", data='{}\n{"broken":', fail="row 2")
        self.cli("facts", "import", "-", data="[]", fail="invalid_data")
        self.cli("facts", "list", "--workspace", "pilot", fail="invalid_request")

    def test_generic_and_package_workspaces_cannot_overwrite_each_other(self):
        initial = self.pilot()
        retail = SAMPLES / "retail-returns"
        pkg = self.cli("package", "install", retail, workspace="store")
        self.cli("ontology", "apply", "-", data=PILOT, workspace="store", fail="workspace_error")
        self.cli("package", "replace", retail, fail="workspace_error")
        self.assertEqual(self.cli("package", "show", workspace="store")["revision"], pkg["revision"])
        self.assertEqual(self.cli("ontology", "show")["revision"], initial["revision"])

    def test_corrupt_snapshot_rejected_on_validate_write_and_rollback(self):
        old = self.pilot()
        new = self.cli("facts", "import", "-", data={**FACTS[0], "id": "P2"})
        with closing(sqlite3.connect(Workspace("pilot").path)) as db, db:
            db.execute("DELETE FROM ontology_relations WHERE snapshot=?", (old["snapshot_id"],))
        self.cli("validate", "--snapshot-id", old["snapshot_id"], fail="do not match")
        self.cli("ontology", "rollback", "--revision", old["revision"],
                 "--expect-revision", new["revision"], fail="do not match")
        self.assertEqual(self.cli("ontology", "show")["revision"], new["revision"])
        self.cli("ontology", "apply", "-", "--expect-revision", new["revision"],
                 data={"remove_facts": [{"type": "Project", "id": "P2"}]}, fail="do not match")
