import json
import subprocess
import sys
import unittest

from tests.test_cli import ROOT, event, lines, quote, review, run, start


class ExampleTests(unittest.TestCase):
    def example(self, name, code):
        r = subprocess.run(
            [sys.executable, "-B", str(ROOT / "quote_audit.py"), "--json",
             str(ROOT / "examples" / name)], capture_output=True, text=True, timeout=5)
        self.assertEqual(r.returncode, code, r.stderr)
        self.assertEqual(r.stderr, "")
        return json.loads(r.stdout)

    def test_mixed_file(self):
        report = self.example("delayed.jsonl", 1)
        self.assertEqual(report["passed"], 1)
        self.assertEqual([row["reason"] for row in report["findings"]],
                         ["LEVEL_LOST", "DUPLICATE_REVIEW", "QUOTE_GAP",
                          "HEARTBEAT_GAP", "EXPIRED"])

    def test_success_file(self):
        r = self.example("clean.jsonl", 0)
        self.assertEqual(r["passed"], 2)

    def test_malformed_tail_gives_no_partial_success(self):
        result = run(lines(start() + [review(12)]) + "{" + " " * 5000)
        self.assertEqual(result.stdout, "")
        self.assertIn("line 6", result.stderr)
        self.assertEqual(result.returncode, 2)

    def test_out_of_order_id_does_not_create_valid_pair(self):
        r = run(lines([review(0)] + start() + [review(1)]), "--json")
        self.assertEqual(r.returncode, 1)
        report = json.loads(r.stdout)
        self.assertEqual(report["passed"], 0)
        self.assertEqual([x["reason"] for x in report["findings"]],
                         ["UNKNOWN_ID", "DUPLICATE_TRIGGER", "DUPLICATE_REVIEW"])

    def test_heartbeat_only_trace_cannot_claim_complete_coverage(self):
        r = run(lines([event("heartbeat", 0), event("end", 2)]), "--json")
        self.assertEqual(r.returncode, 1)
        self.assertEqual(json.loads(r.stdout)["findings"], [{"at": 2, "reason": "NO_QUOTE"}])

    def test_quote_only_trace_reports_missing_heartbeat(self):
        r = run(lines([quote(0)]), "--json")
        self.assertEqual(r.returncode, 1)
        self.assertEqual(json.loads(r.stdout)["findings"], [{"at": 0, "reason": "NO_HEARTBEAT"}])
