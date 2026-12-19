# Trace contract · v0.1

One UTF-8 JSON object per line. Use an ordered observation clock in integer milliseconds. Time may be relative to the start of a test. Ties use file order. No wall clock, sorting or look-ahead. Each line including its newline is limited to 4,096 bytes. Unknown keys, duplicate keys, blank lines and malformed values fail the entire run.

All events have `kind` and `at`. Use nonnegative integers up to 2^63 − 1 for times and positive integers in that range for other numbers. Prices are in one common tick unit. IDs are 1–48 ASCII letters, digits, underscores or hyphens. Use opaque synthetic IDs.

| kind | Additional required fields | Meaning |
|---|---|---|
| heartbeat | none | The monitoring process was observed. |
| quote | bid, ask | A fresh observation with bid ≤ ask. Use only fresh arrivals, never cached polls. |
| position | side, qty | A change to a long or short position. Side must be `long` or `short`. Quantity is in arbitrary units. |
| flat | none | The position closed. |
| trigger | id, level, ttl_ms | Record a target alert. Its deadline is the trigger time plus the TTL. |
| review | id | Check the first reply against the current observation. |
| end | none | Optional final observation time. No later event is allowed. |

## Evidence rules

- Begin with no position and no timestamps. Each position or flat event starts a new generation even if the new size equals the old one. Send changes only.
- A source stays fresh through its age limit. Report one gap at the first event strictly beyond it, even when that very event restores the source. A new observation ends the gap. A missing source is reported at trigger time or, if never seen, at the end of the trace. An initial period before the first observation cannot be timed.
- At trigger and review, require a position, both fresh channels, and bid ≥ level for long or ask ≤ level for short. A temporary excursion between these checks is allowed. The tool does not model a continuous barrier.
- Trigger IDs are single-use across the file. An unknown review reserves that ID. A rejected trigger remains invalid. The first review consumes a valid trigger even on failure. A pending alert at EOF yields UNREVIEWED. No missing reply is fabricated.
- A review checks identity before age, then sources and price. Age must be strictly below the TTL. One primary reason is reported per rejected event. Channel gaps are reported independently. A later valid review after source recovery does not erase earlier gaps.

## Output

JSON contains integer `events`, integer `passed` (valid reviews) and an ordered array `findings`. Each finding has detection time `at` and a `reason`. Depending on type it also has `id`, `elapsed_ms`, `price` and `level`, or `age_ms` and `limit_ms`. Gaps show elapsed time at detection. They do not estimate lost ticks.

| Reason | Interpretation |
|---|---|
| QUOTE_GAP / HEARTBEAT_GAP | First observation beyond the limit. |
| NO_QUOTE / NO_HEARTBEAT | No observation for that source yet. |
| STALE_QUOTE / STALE_HEARTBEAT | Alert or review relied on old evidence. |
| NO_POSITION / POSITION_CHANGED | No position at alert, or a different generation at review. |
| LEVEL_NOT_MET / LEVEL_LOST | Wrong side of target at trigger or review. |
| UNKNOWN_ID / INVALID_TRIGGER | Unknown ID or a previously rejected trigger. |
| DUPLICATE_TRIGGER / DUPLICATE_REVIEW | Reused ID or repeated reply. |
| EXPIRED / UNREVIEWED | Review time reached the deadline or no review arrived. |

Memory grows with IDs and findings. Split long archives at independent sessions. Segment scheduled closures before replay. The CLI reads files or stdin, writes to stdout and stderr, and creates no report files on its own.
