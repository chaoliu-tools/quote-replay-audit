"""Black-box regression cases. All prices and times are invented."""
import json
from pathlib import Path
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]


def run(text, *args):
    return subprocess.run(
        [sys.executable, "-B", str(ROOT / "quote_audit.py"), *args, "-"],
        input=text, text=True, capture_output=True, timeout=5,
    )


def quote(at, bid=100, ask=102):
    return dict(at=at, kind="quote", bid=bid, ask=ask)


def position(at=0, side="long", qty=2):
    return dict(at=at, kind="position", side=side, qty=qty)


def event(kind, at, **extra):
    return dict(at=at, kind=kind, **extra)


def start(side="long", level=100, ttl=500):
    return [event("heartbeat", 0), position(side=side), quote(0),
            event("trigger", 0, id="A", level=level, ttl_ms=ttl)]


def review(at):
    return event("review", at, id="A")


def lines(rows):
    return "".join(json.dumps(row) + "\n" for row in rows)


class ReplayTests(unittest.TestCase):
    def report(self, rows, code=1, *args):
        result = run(lines(rows), "--json", *args)
        self.assertEqual(result.returncode, code, result.stderr)
        self.assertEqual(result.stderr, "")
        return json.loads(result.stdout)

    def reasons(self, rows, want, *args):
        report = self.report(rows, 1, *args)
        self.assertEqual([i["reason"] for i in report["findings"]], want)
        return report

    def test_valid_before_expiry(self):
        r = self.report(start() + [review(499)], 0)
        self.assertEqual(r["passed"], 1)
        self.assertEqual(r["findings"], [])

    def test_long_needs_bid_even_when_ask_is_high(self):
        r = self.reasons(start() + [quote(80, 99, 102), review(90)], ["LEVEL_LOST"])
        self.assertEqual(r["findings"][0]["price"], 99)
        self.assertEqual(r["findings"][0]["elapsed_ms"], 90)

    def test_short_needs_ask(self):
        rows = start("short", 102) + [quote(10, 99, 103), review(11)]
        self.reasons(rows, ["LEVEL_LOST"])
        self.report(start("short", 102) + [review(10)], 0)

    def test_trigger_not_repaired_by_future_price(self):
        self.reasons(start(level=101) + [quote(10, 101, 102), review(11)],
                     ["LEVEL_NOT_MET", "INVALID_TRIGGER"])

    def test_expiry_is_exclusive(self):
        self.reasons(start() + [review(500)], ["EXPIRED"])

    def test_first_failed_review_consumes_id(self):
        self.reasons(start() + [review(500), review(501)], ["EXPIRED", "DUPLICATE_REVIEW"])

    def test_second_trigger_does_not_overwrite_first(self):
        r = self.reasons(start() + [event("trigger", 1, id="A", level=99, ttl_ms=999),
                                   review(500)], ["DUPLICATE_TRIGGER", "EXPIRED"])
        self.assertEqual(r["passed"], 0)

    def test_orphan_and_pending_are_distinct(self):
        self.reasons(start() + [event("review", 3, id="B")], ["UNKNOWN_ID", "UNREVIEWED"])

    def test_same_size_reopen_invalidates_old_trigger(self):
        self.reasons(start() + [event("flat", 1), position(2), review(3)], ["POSITION_CHANGED"])

    def test_partial_exit_invalidates_trigger(self):
        self.reasons(start() + [position(1, qty=1), review(3)], ["POSITION_CHANGED"])

    def test_no_position(self):
        rows = start()
        del rows[1]
        self.reasons(rows, ["NO_POSITION"])

    def test_missing_sources(self):
        self.reasons(start()[1:], ["NO_HEARTBEAT"])
        self.reasons(start()[:2] + start()[3:], ["NO_QUOTE"])

    def test_gap_appears_once_until_recovery(self):
        self.reasons(start() + [review(21), event("heartbeat", 22), quote(23)],
                     ["QUOTE_GAP", "STALE_QUOTE"], "--quote-ms", "20")

    def test_heartbeat_gap_is_independent(self):
        self.reasons(start() + [quote(21), review(22)], ["HEARTBEAT_GAP", "STALE_HEARTBEAT"],
                     "--heartbeat-ms", "20")

    def test_equal_age_allowed(self):
        self.report(start() + [review(20)], 0, "--quote-ms", "20", "--heartbeat-ms", "20")

    def test_gap_on_recovery_and_explicit_end(self):
        self.reasons([event("heartbeat", 0), quote(0), quote(21), event("end", 42)], ["QUOTE_GAP", "QUOTE_GAP"],
                     "--quote-ms", "20")

    def test_text_shows_reason_and_id(self):
        result = run(lines(start() + [review(500)]))
        self.assertEqual(result.returncode, 1)
        self.assertIn("EXPIRED", result.stdout)
        self.assertIn("A", result.stdout)


class InvalidInputTests(unittest.TestCase):
    def invalid(self, value, *args):
        r = run(value, "--json", *args)
        self.assertEqual(r.returncode, 2)
        self.assertEqual(r.stdout, "")
        self.assertNotIn("Traceback", r.stderr)
        self.assertNotIn("PRIVATE_SAMPLE", r.stderr)
        self.assertIn("error", r.stderr.lower())

    def test_malformed_and_extra_fields(self):
        for value in ("", "{", "[]", '{"at":1,"at":2,"kind":"end"}',
                      '{"kind":"end","at":1,"name":"PRIVATE_SAMPLE"}',
                      '{"kind":"heartbeat","at":NaN}', '{"at":0,"kind":"other"}'):
            with self.subTest(value=value):
                self.invalid(value)

    def test_invalid_numbers(self):
        for row in (quote(0, 101, 100), quote(0, 0), quote(1, 1.5),
                    quote(False), position(qty=0), position(side="none"),
                    event("trigger", 0, id="A", level=1, ttl_ms=0)):
            with self.subTest(row=row):
                self.invalid(lines([row]))

    def test_no_reordering_no_trailing_events(self):
        self.invalid(lines([quote(2), quote(1)]))
        self.invalid(lines([event("end", 1), quote(2)]))

    def test_untrusted_identifier(self):
        self.invalid(lines([event("review", 1, id="<PRIVATE_SAMPLE>")]))

    def test_invalid_threshold(self):
        self.invalid(lines([quote(1)]), "--quote-ms", "0")
