"""Offline replay of single-instrument quote and review events."""
import argparse
import json
import re
import sys
from dataclasses import dataclass
from typing import Optional

__version__ = "0.1.0"
MAX_INT = 2**63 - 1
MAX_LINE = 4096
FIELDS = {
    "heartbeat": set(), "end": set(), "flat": set(),
    "quote": {"bid", "ask"}, "position": {"side", "qty"},
    "trigger": {"id", "level", "ttl_ms"}, "review": {"id"},
}


class InputError(ValueError):
    """A safe message, without the original input."""


def unique_object(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise InputError("duplicate field")
    return result


def parse(line):
    try:
        row = json.loads(line.decode("utf-8"), object_pairs_hook=unique_object)
    except (ValueError, RecursionError):
        raise InputError("invalid JSON, duplicate field or invalid UTF-8") from None
    if not isinstance(row, dict) or not isinstance(row.get("kind"), str):
        raise InputError("expected an event object with a kind")
    kind = row["kind"]
    if kind not in FIELDS or set(row) != FIELDS[kind] | {"kind", "at"}:
        raise InputError("unknown kind, missing field or unexpected field")
    for name in ("at", "bid", "ask", "qty", "level", "ttl_ms"):
        if name in row:
            minimum = 0 if name == "at" else 1
            if type(row[name]) is not int or not minimum <= row[name] <= MAX_INT:
                raise InputError(f"invalid integer for {name}")
    if kind == "quote" and row["bid"] > row["ask"]:
        raise InputError("crossed quote")
    if kind == "position" and row["side"] not in ("long", "short"):
        raise InputError("invalid side")
    if "id" in row and (not isinstance(row["id"], str) or
                        not re.fullmatch(r"[a-zA-Z0-9_-]{1,48}", row["id"])):
        raise InputError("invalid event id")
    return row


def events(stream):
    last, ended, number = -1, False, 0
    while True:
        raw = stream.readline(MAX_LINE + 1)
        if not raw:
            break
        number += 1
        try:
            if len(raw) > MAX_LINE:
                raise InputError("event exceeds 4096 bytes")
            if ended:
                raise InputError("event after end")
            row = parse(raw)
            if row["at"] < last:
                raise InputError("time went backwards")
        except InputError as exc:
            raise InputError(f"line {number}: {exc}") from None
        last, ended = row["at"], row["kind"] == "end"
        yield row
    if number == 0:
        raise InputError("empty trace")


@dataclass
class Channel:
    limit: int
    last: Optional[int] = None
    stale: bool = False

    def check(self, now, arrived):
        gap = None
        if self.last is not None and not self.stale and now - self.last > self.limit:
            self.stale = True
            gap = now - self.last
        if arrived:
            self.last, self.stale = now, False
        return gap


@dataclass
class Trigger:
    at: int
    level: int
    ttl: int
    generation: int


class Replay:
    def __init__(self, quote_ms=1000, heartbeat_ms=5000):
        self.channels = {"quote": Channel(quote_ms), "heartbeat": Channel(heartbeat_ms)}
        self.generation = 0
        self.side = None
        self.price = {}
        self.seen = set()
        self.pending = {}
        self.reviewed = set()
        self.findings = []
        self.passed = 0

    def flag(self, at, reason, **details):
        self.findings.append(dict(at=at, reason=reason, **details))

    def failed_check(self, level, lost=False):
        if self.side is None:
            return "NO_POSITION"
        for name, channel in self.channels.items():
            if channel.last is None:
                return "NO_" + name.upper()
            if channel.stale:
                return "STALE_" + name.upper()
        value = self.price[self.side]
        reached = value >= level if self.side == "long" else value <= level
        if not reached:
            return "LEVEL_LOST" if lost else "LEVEL_NOT_MET"
        return None

    def trigger(self, at, id, level, ttl_ms):
        if id in self.seen:
            self.flag(at, "DUPLICATE_TRIGGER", id=id)
            return
        self.seen.add(id)
        failure = self.failed_check(level)
        if failure:
            self.flag(at, failure, id=id)
        else:
            self.pending[id] = Trigger(at, level, ttl_ms, self.generation)

    def review(self, at, id):
        if id in self.reviewed:
            self.flag(at, "DUPLICATE_REVIEW", id=id)
            return
        self.reviewed.add(id)
        trigger = self.pending.pop(id, None)
        if trigger is None:
            self.flag(at, "INVALID_TRIGGER" if id in self.seen else "UNKNOWN_ID", id=id)
            self.seen.add(id)
            return
        elapsed = at - trigger.at
        if trigger.generation != self.generation:
            reason = "POSITION_CHANGED"
        elif elapsed >= trigger.ttl:
            reason = "EXPIRED"
        else:
            reason = self.failed_check(trigger.level, lost=True)
        if reason:
            info = dict(id=id, elapsed_ms=elapsed)
            if reason == "LEVEL_LOST":
                info.update(price=self.price[self.side], level=trigger.level)
            self.flag(at, reason, **info)
        else:
            self.passed += 1

    def apply(self, row):
        at, kind = row["at"], row["kind"]
        # Detect a gap before overwriting the last observation on recovery.
        for name, channel in self.channels.items():
            age = channel.check(at, name == kind)
            if age is not None:
                self.flag(at, name.upper() + "_GAP", age_ms=age, limit_ms=channel.limit)
        if kind in ("position", "flat"):
            self.generation += 1
            self.side = row.get("side")
        elif kind == "quote":
            self.price = {"long": row["bid"], "short": row["ask"]}
        elif kind == "trigger":
            self.trigger(at, row["id"], row["level"], row["ttl_ms"])
        elif kind == "review":
            self.review(at, row["id"])

    def run(self, stream):
        count = 0
        for count, row in enumerate(events(stream), 1):
            self.apply(row)
        for name, channel in self.channels.items():
            reason = "NO_" + name.upper()
            if channel.last is None and not any(f["reason"] == reason for f in self.findings):
                self.flag(row["at"], reason)
        for key, trigger in self.pending.items():
            self.flag(row["at"], "UNREVIEWED", id=key, elapsed_ms=row["at"] - trigger.at)
        return dict(events=count, passed=self.passed, findings=self.findings)


def positive(value):
    n = int(value)
    if not 1 <= n <= MAX_INT:
        raise argparse.ArgumentTypeError("expected a positive duration")
    return n


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("trace", help="UTF-8 JSON Lines file, or - for standard input")
    cli.add_argument("--quote-ms", type=positive, default=1000, help="max quote age (1000)")
    cli.add_argument("--heartbeat-ms", type=positive, default=5000, help="max heartbeat age (5000)")
    cli.add_argument("--json", action="store_true", help="emit one JSON report")
    args = cli.parse_args()
    audit = Replay(args.quote_ms, args.heartbeat_ms)
    try:
        if args.trace == "-":
            report = audit.run(sys.stdin.buffer)
        else:
            with open(args.trace, "rb") as stream:
                report = audit.run(stream)
    except InputError as exc:
        cli.error(str(exc))
    except OSError:
        cli.error("cannot read trace")
    if args.json:
        print(json.dumps(report, sort_keys=True))
    else:
        for finding in report["findings"]:
            details = " ".join(f"{k}={v}" for k, v in finding.items() if k not in ("at", "reason"))
            print(f"{finding['at']:>9} ms  {finding['reason']:<20} {details}")
        print(f"{report['events']} events, {report['passed']} passed reviews, "
              f"{len(report['findings'])} findings")
    return 1 if report["findings"] else 0


if __name__ == "__main__":
    sys.exit(main())
