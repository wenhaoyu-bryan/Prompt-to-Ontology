"""Verify the Pages build, including project-subpath navigation and demo provenance."""

import json
import re
import tempfile
import unittest
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin, urlsplit

from build import SAMPLE, build, source_revision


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
