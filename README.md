# Quote Replay Audit

[中文说明](README.zh-CN.md) · [Event format](FORMAT.md) · [Contributing](CONTRIBUTING.md) · MIT

**What changed between a price alert and the reply?** This small, offline Python tool replays a single stream of quotes, heartbeats and simulated review events. It identifies stale observations, changed positions, expired reviews and duplicate IDs.

Python 3.9+ · Standard library only · No account, broker, model or network connection required

## Try it in 30 seconds

From the unpacked directory:

```sh
python3 quote_audit.py examples/clean.jsonl
python3 quote_audit.py examples/delayed.jsonl
```

On Windows use `py -3` in place of `python3`. The first trace passes two reviews. The second intentionally exits with status 1:

```text
      211 ms  LEVEL_LOST           id=alpha elapsed_ms=196 price=129 level=130
      212 ms  DUPLICATE_REVIEW     id=alpha
     5600 ms  QUOTE_GAP            age_ms=5390 limit_ms=1000
     5600 ms  HEARTBEAT_GAP        age_ms=5600 limit_ms=5000
     5820 ms  EXPIRED              id=gamma elapsed_ms=200
14 events, 1 passed reviews, 5 findings
```

At 15 ms the bid reaches 130. At 211 ms the ask is still 131, but the bid has dropped to 129. A long exit uses the bid. Checking the wrong side would miss the change. A second reply cannot revive the first alert. A later reply at the exact expiry boundary fails even though its price still qualifies.

## Use in a regression suite

```sh
python3 quote_audit.py --json --quote-ms 1000 --heartbeat-ms 5000 examples/clean.jsonl
python3 quote_audit.py --json - < examples/clean.jsonl
python3 -B -m unittest discover -v
```

| Exit | Meaning |
|---|---|
| 0 | No findings in the supplied trace. Check the passed count for coverage. |
| 1 | At least one finding. The report goes to stdout. |
| 2 | Invalid input or unreadable file. No partial report is emitted. |

The thresholds are example values. Quote silence can reflect an inactive market or missing logging. A gap alone cannot identify its cause. A passed review establishes only the checks described in [FORMAT.md](FORMAT.md). It cannot demonstrate an order was sent, filled or profitable.

Use synthetic or properly sanitized input. Event IDs appear in reports. Keep operational logs and credentials out of public issues. No model calls, order submission, account access, live feed or automatic repair is included.
