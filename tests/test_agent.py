import copy
import io
import json
import runpy
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from main import ROOT, analyze, load_archive, model_note, read_json


class KnowledgeAgentTests(unittest.TestCase):
    def setUp(self):
        self.projects = load_archive(ROOT / "archive")
        self.request = read_json(ROOT / "examples/new_requirements.json")

    def run_analysis(self):
        return analyze(self.request, self.projects)

    def test_demo_decisions(self):
        rows = self.run_analysis()["rows"]
        self.assertEqual([r["status"] for r in rows], ["reuse", "adapt", "review", "gap"])
        self.assertEqual(rows[1]["candidates"][0]["issues"][0]["id"], "BUG-A17")
        self.assertIn("規格 64、韌體 32、測試 32", rows[2]["reason"])

    def test_capacity_equal_to_minimum_is_reusable(self):
        self.request["requirements"][0]["minimum"] = 4
        self.assertEqual(self.run_analysis()["rows"][0]["status"], "reuse")

    def test_archive_filter(self):
        trace = self.run_analysis()
        self.assertEqual(trace["excluded_projects"], ["core_b"])
        self.assertEqual(trace["rows"][3]["candidates"], [])
        self.request["controller"] = "SIM-B"
        self.assertEqual(self.run_analysis()["rows"][3]["status"], "reuse")

    def test_unknown_controller_needs_review(self):
        self.request["controller"] = "SIM-NEW"
        self.assertTrue(all(r["status"] == "review" for r in self.run_analysis()["rows"]))

    def test_missing_evidence_needs_review(self):
        del self.projects[0]["tests"]["read_attempts"]
        self.assertEqual(self.run_analysis()["rows"][0]["status"], "review")

    def test_wrong_units_and_failed_boundaries_need_review(self):
        test = self.projects[0]["tests"]["read_attempts"]
        for key, bad in [("unit", "ms"), ("result", "fail"), ("rejected", 6)]:
            with self.subTest(key=key), patch.dict(test, {key: bad}):
                self.assertEqual(self.run_analysis()["rows"][0]["status"], "review")

    def test_rank_reusable_project_and_keep_conflicting_candidate(self):
        new = copy.deepcopy(self.projects[0])
        new["name"] = "core_c"
        new["spec"]["queue_depth"]["capacity"] = 32
        self.projects.append(new)
        row = self.run_analysis()["rows"][2]
        self.assertEqual(row["status"], "reuse")
        self.assertEqual([c["status"] for c in row["candidates"]], ["reuse", "review"])

    def test_invalid_requirements_rejected(self):
        req = self.request["requirements"][1]
        for key, value in [("id", "R1"), ("minimum", True), ("minimum", -1), ("minimum", 0)]:
            with self.subTest(key=key, value=value), patch.dict(req, {key: value}):
                with self.assertRaises(ValueError):
                    self.run_analysis()

    def test_recorded_boundaries_against_firmware(self):
        for project in self.projects:
            firmware = ROOT / "archive" / project["name"] / "firmware.py"
            accepts = runpy.run_path(str(firmware))["accepts"]
            for feature, record in project["tests"].items():
                with self.subTest(project=project["name"], feature=feature):
                    self.assertTrue(accepts(feature, record["accepted"]))
                    self.assertFalse(accepts(feature, record["rejected"]))

    def test_citations_point_to_source_values(self):
        for row in self.run_analysis()["rows"]:
            for hit in row["candidates"]:
                for kind, entry in hit["evidence"].items():
                    path, number = entry["source"].rsplit(":", 1)
                    line = (ROOT / "archive" / path).read_text(encoding="utf-8").splitlines()[int(number)-1]
                    if kind == "firmware":
                        self.assertEqual(line, f"{entry['symbol']} = {entry['value']}")
                    else:
                        self.assertEqual(json.loads(line)["feature"], row["requirement"]["feature"])

    def test_cli_writes_report_and_trace(self):
        with tempfile.TemporaryDirectory() as out:
            result = subprocess.run([sys.executable, str(ROOT / "main.py"), "--out", out],
                                    cwd=out, text=True, capture_output=True, check=True)
            folder = Path(result.stdout.splitlines()[-1])
            self.assertEqual(read_json(folder / "trace.json"), self.run_analysis())
            self.assertIn("BUG-A17", (folder / "matrix.md").read_text(encoding="utf-8"))

    @patch.dict("os.environ", {"OPENAI_API_KEY": "unit-test-token"})
    @patch("main.urlopen")
    def test_optional_model_gets_retrieved_evidence(self, open_url):
        reply = {"status": "completed", "output": [{"type": "message", "content": [
            {"type": "output_text", "text": "請檢查 BUG-A17。"}]}]}
        open_url.return_value = io.BytesIO(json.dumps(reply).encode())
        self.assertIn("BUG-A17", model_note("gpt-4.1-mini", self.run_analysis()))
        request = open_url.call_args.args[0]
        self.assertEqual(request.full_url, "https://api.openai.com/v1/responses")
        payload = json.loads(request.data)
        self.assertEqual(payload["model"], "gpt-4.1-mini")
        self.assertIn("core_a/firmware.py:", payload["input"])
        self.assertNotIn("core_b/firmware.py:", payload["input"])


if __name__ == "__main__":
    unittest.main()
