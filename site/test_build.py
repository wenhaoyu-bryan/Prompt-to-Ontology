"""Verify the Pages build, including project-subpath navigation and demo provenance."""

import hashlib
import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
import unittest
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin, urlsplit

from build import REPOSITORY, ROOT, SAMPLE, build, source_revision


class Document(HTMLParser):
    def __init__(self, markup):
        super().__init__()
        self.ids = set()
        self.targets = []
        self.language = None
        self.feed(markup)

    def handle_starttag(self, tag, attributes):
        attrs = dict(attributes)
        if tag == "html":
            self.language = attrs.get("lang")
        if "id" in attrs:
            self.ids.add(attrs["id"])
        for key in ("href", "src"):
            if key in attrs:
                self.targets.append(attrs[key])


class SiteBuildTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temporary = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temporary.cleanup)
        cls.output = Path(temporary.name) / "Prompt-to-Ontology"
        build(cls.output, "HEAD")
        cls.pages = {
            page: (cls.output / page / "index.html").read_text(encoding="utf-8")
            for page in ("", "zh/")
        }

    def payload(self, page=""):
        script = re.search(r'<script type="application/json" id="site-data">(.*?)</script>', self.pages[page])
        return json.loads(script.group(1))

    def test_localized_pages_work_under_the_repository_path(self):
        base = "http://example.test/Prompt-to-Ontology/"
        for page, lang, switch in [("", "en", "./zh/"), ("zh/", "zh-CN", "../")]:
            with self.subTest(page=page):
                document = Document(self.pages[page])
                self.assertEqual(document.language, lang)
                self.assertIn(f"git clone --depth 1 {REPOSITORY}.git", self.pages[page])
                self.assertIn(switch, document.targets)
                for target in document.targets:
                    if urlsplit(target).scheme:
                        continue
                    url = urlsplit(urljoin(base + page, target))
                    self.assertTrue(url.path.startswith("/Prompt-to-Ontology/"), target)
                    file = self.output / url.path.removeprefix("/Prompt-to-Ontology/")
                    if file.is_dir():
                        file /= "index.html"
                    self.assertTrue(file.is_file(), target)
                    if url.fragment:
                        self.assertIn(url.fragment, document.ids, target)
        self.assertEqual(self.payload()["demo"], self.payload("zh/")["demo"])

    def test_pilot_snapshots_match_the_cli_for_both_independent_edits(self):
        pilot = self.payload()["demo"]["pilot"]
        versions = pilot["snapshots"]
        sample = ROOT / "sample-data" / "project-records"
        with tempfile.TemporaryDirectory() as home:
            def cli(*args):
                return json.loads(subprocess.check_output(
                    [sys.executable, "-B", "-m", "p2o", *args, "--json"],
                    env={**os.environ, "P2O_HOME": home}, cwd=ROOT / "backend",
                ))

            cli("ontology", "create", "pilot", "--schema", sample / "schema.json")
            for kind in ("facts", "relations"):
                cli(kind, "import", sample / f"{kind}.jsonl", "--workspace", "pilot", "--source-root", sample)
            base = cli("ontology", "apply", sample / "decisions.json", "--workspace", "pilot")
            self.assertEqual(base["snapshot_id"], versions["original"]["snapshot_id"])
            for name, status in (("rejected", "failed"), ("missing-review", "unknown")):
                report = cli("ontology", "impact", sample / f"{name}.json", "--workspace", "pilot",
                             "--source-root", sample, "--at", pilot["at"])
                item, = report["items"]
                self.assertEqual(report["base_snapshot_id"], base["snapshot_id"])
                self.assertEqual(report["snapshot_id"], versions[name]["snapshot_id"])
                self.assertEqual(item["before"]["status"], "passed")
                self.assertEqual(item["after"]["status"], status)
                self.assertEqual(item["after"]["rule_outcomes"], versions[name]["result"]["rule_outcomes"])
                self.assertEqual(item["edited_records"], pilot["comparisons"]["original"][name]["edited_records"])
                self.assertEqual(item["changed_rules"], ["acceptance"])

    def test_evidence_stays_on_its_snapshot_when_a_link_is_removed(self):
        pilot = self.payload()["demo"]["pilot"]
        original, rejected, missing = (pilot["snapshots"][k] for k in ("original", "rejected", "missing-review"))
        self.assertTrue(original["records"]["A1"]["properties"]["approved"])
        self.assertFalse(rejected["records"]["A1"]["properties"]["approved"])
        self.assertEqual(missing["records"]["A1"], original["records"]["A1"])
        self.assertNotIn("R4", missing["records"])
        self.assertEqual(missing["result"]["gaps"][0]["reason"], "missing_link:REVIEWS")
        self.assertEqual(missing["result"]["gaps"][0]["at"]["id"], "V1")
        self.assertIn("/blob/" + source_revision("HEAD") + "/sample-data/project-records/", pilot["source"])
        for version in pilot["snapshots"].values():
            self.assertEqual(version["facts"] + version["relations"], len(version["records"]))
            for row in version["records"].values():
                ref, = row["evidence"]
                source = ROOT / "sample-data" / "project-records" / ref["source"]
                line = source.read_text(encoding="utf-8").splitlines()[int(ref["locator"][1:]) - 1]
                self.assertEqual(row["excerpt"], line)
                self.assertEqual(ref["sha256"], hashlib.sha256(line.encode()).hexdigest())
        for left, targets in pilot["comparisons"].items():
            for right, diff in targets.items():
                self.assertEqual(diff["change"], "unchanged" if left == right else "status_changed")
                for edit in diff["edited_records"]:
                    for key, absent in ((left, "added"), (right, "removed")):
                        self.assertEqual(edit["id"] in pilot["snapshots"][key]["records"], edit["change"] != absent)

    def test_pilot_controls_and_agent_prompt_have_both_locales(self):
        for page, html in self.pages.items():
            pilot = self.payload(page)["demo"]["pilot"]
            labels = self.payload(page)["interface"]["lab"]
            self.assertEqual(set(labels["scenarios"]), set(pilot["snapshots"]))
            self.assertEqual(set(labels["statuses"]), {"passed", "failed", "unknown"})
            self.assertIn(pilot["at"], html)
            self.assertIn('href="#playground"', html)
            self.assertIn('href="#demo"', html)
            self.assertIn('data-setup="pilot"', html)
            for panel in ("overview", "graph", "changes"):
                self.assertIn(f'data-panel="{panel}"', html)
            for marker in ("{before}", "{after}", "{at}"):
                self.assertIn(marker, labels["prompt"])

    def test_sample_matches_existing_acceptance_cases(self):
        cases = {case["id"]: case for case in self.payload()["demo"]["cases"]}
        gold = [
            line for answer in json.loads((SAMPLE / "gold.json").read_bytes())["answers"]
            for line in answer["lines"]
        ]
        self.assertEqual(set(cases), {line["order_line_id"] for line in gold})
        for line in gold:
            with self.subTest(line=line["order_line_id"]):
                case = cases[line["order_line_id"]]
                result = case["current"]
                for name in ("status", "reason_code", "deadline_at"):
                    self.assertEqual(result[name], line[name])
                self.assertEqual(result["policy"]["policy_id"], line["policy_id"])
                self.assertEqual(result["policy"]["return_window_days"], line["return_window_days"])
                self.assertEqual(case["draft"]["input_snapshot_id"], result["snapshot_id"])
                self.assertNotIn("web_path", case["draft"])

    def test_draft_changes_only_line_b_and_keeps_its_evidence(self):
        demo = self.payload()["demo"]
        cases = {case["id"]: case for case in demo["cases"]}
        changed = [line for line, case in cases.items() if case["draft"]["status"] != case["current"]["status"]]
        self.assertEqual(changed, ["LINE-B"])
        b = cases["LINE-B"]
        self.assertEqual(b["draft"]["status"], "eligible")
        self.assertEqual(b["draft"]["deadline_at"], "2026-12-07T12:00:00Z")
        self.assertEqual(b["draft"]["evidence"], b["current"]["evidence"])
        self.assertEqual(b["draft"]["evidence"]["delivery"]["record_id"], "EV-B-DEL")
        c = cases["LINE-C"]
        self.assertEqual(c["draft"]["status"], "unknown")
        self.assertIsNone(c["draft"]["deadline_at"])
        self.assertEqual(c["sources"]["shipment"]["record"]["event_id"], "EV-C-SHIP")
        self.assertNotIn("delivery", c["sources"])

    def test_policy_preview_controls_and_impact_are_localized(self):
        cta = {"": "Why did this return expire?", "zh/": "看看这笔退货为什么超期"}
        note = {
            "": "Preview only. The active policy stays unchanged.",
            "zh/": "仅试算，不更改生效政策。",
        }
        for page, html in self.pages.items():
            with self.subTest(page=page):
                self.assertIn(cta[page], html)
                self.assertIn(f'id="preview-note">{note[page]}', html)
                self.assertIn('aria-describedby="preview-note"', html)
                self.assertIn('id="draft-impact" role="status"', html)
                labels = self.payload(page)["interface"]["draft_changes"]
                self.assertEqual(set(labels), {"none", "one", "many", "line"})
                self.assertIn("{changes}", labels["one"])
                self.assertIn("{count}", labels["many"])
                self.assertIn("{before} → {after}", labels["line"])

    def test_workspace_links_resolve_to_the_same_records_as_the_evaluator(self):
        demo = self.payload()["demo"]
        catalog = demo["catalog"]
        self.assertEqual([group["kind"] for group in catalog], ["policy", "order", "order_line", "event"])
        revision = source_revision("HEAD")
        graph = {}
        parents = set()
        for group in catalog:
            rows = {row["id"]: row for row in group["objects"]}
            self.assertEqual(len(rows), len(group["objects"]))
            graph[group["kind"]] = rows
            for identifier, row in rows.items():
                source = row["source"]
                self.assertEqual(source["record"][group["key"]], identifier)
                self.assertEqual(set(source["record"]), set(group["fields"]))
                self.assertIn(f'/blob/{revision}/sample-data/retail-returns/{group["file"]}#L', source["url"])
                if parents:
                    self.assertIn(row["parent"], parents)
            parents = set(rows)

        self.assertEqual(set(graph["order_line"]), {case["id"] for case in demo["cases"]})
        for case in demo["cases"]:
            for decision in (case["current"], case["draft"]):
                order = graph["order"][decision["order_id"]]
                self.assertEqual(order["parent"], decision["policy"]["policy_id"])
                self.assertEqual(graph["order_line"][case["id"]]["parent"], order["id"])
                delivery = decision["evidence"]["delivery"]
                if delivery:
                    event = graph["event"][delivery["record_id"]]
                    self.assertEqual(event["parent"], case["id"])
                    self.assertEqual(event["source"]["record"]["event_type"], "delivered")
                else:
                    events = [
                        row["source"]["record"]["event_type"] for row in graph["event"].values()
                        if row["parent"] == case["id"]
                    ]
                    self.assertNotIn("delivered", events)
        self.assertEqual(graph["event"]["EV-C-SHIP"]["parent"], "LINE-C")

    def test_rule_shortcuts_open_existing_cases_in_both_languages(self):
        demo = self.payload()["demo"]
        case_ids = {case["question"] for case in demo["cases"]}
        for rule in demo["rules"]:
            self.assertTrue(rule["question_ids"])
            self.assertTrue(set(rule["question_ids"]) <= case_ids)
            for lang in ("en", "zh"):
                self.assertTrue(rule[f"title_{lang}"])
                self.assertTrue(rule[f"rationale_{lang}"])
        rules = {rule["id"]: rule for rule in demo["rules"]}
        missing = next(case for case in demo["cases"] if case["id"] == "LINE-C")
        self.assertIn(missing["question"], rules["RET-R03"]["question_ids"])
        for page in self.pages:
            self.assertEqual(set(self.payload(page)["interface"]["types"]),
                             {column["kind"] for column in demo["catalog"]})

    def test_cli_uses_the_selected_current_case_and_keeps_web_setup_separate(self):
        for page, html in self.pages.items():
            demo = self.payload(page)["demo"]
            commands = re.search(r'<code id="setup-code">(.*?)</code>', html, re.S).group(1)
            self.assertEqual(commands.splitlines()[0], f"git clone --depth 1 {REPOSITORY}.git p2o-cli")
            self.assertIn(f'href="{REPOSITORY}/blob/main/docs/cli.md"', html)
            self.assertIn("python -m pip install .", commands)
            self.assertNotIn("docker", commands)
            self.assertIn('data-setup="cli" aria-pressed="true"', html)
            for row in demo["cases"]:
                self.assertEqual(shlex.split(row["cli"]), ["--line", row["id"], "--at", row["current"]["requested_at"]])
                if row["id"] == demo["featured"]:
                    self.assertIn(row["cli"] + " --json", commands)
            self.assertIn("docker compose up --build --wait -d", html)

    def test_cli_reproduces_each_published_decision(self):
        for row in self.payload()["demo"]["cases"]:
            with self.subTest(line=row["id"]):
                raw = subprocess.check_output(
                    [sys.executable, "-m", "p2o", "check", "return-eligibility",
                     "--data", str(SAMPLE), *shlex.split(row["cli"]), "--json"],
                    cwd=ROOT / "backend",
                )
                decision, = json.loads(raw)["decisions"]
                # The static site has no local application route.
                decision.pop("web_path", None)
                self.assertEqual(decision, row["current"])

    def test_source_links_pin_the_build_input(self):
        revision = source_revision("HEAD")
        for case in self.payload()["demo"]["cases"]:
            for source in case["sources"].values():
                file = source["file"]
                line = source["line"]
                self.assertIn(f"/blob/{revision}/sample-data/retail-returns/{file}#L{line}", source["url"])
                row = (SAMPLE / file).read_text(encoding="utf-8").splitlines()[line - 1]
                self.assertIn(next(iter(source["record"].values())), row)


if __name__ == "__main__":
    unittest.main()
