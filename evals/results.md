# Eval results

Run on 2026-12-25 17:07

| Measure | Result |
|---|---|
| Task success | 24/25 (96%) |
| Intents with a constraint violation | 0 |
| Runs stopped by an error | 1 |
| Average tool calls per intent | 3.2 |
| Average latency per message | 16.2 s |
| Average cost per intent (paid-tier price) | $0.0110 |

## Failures

- 24: "chinese food, I am allergic to soy" (Chennai): error: timed out

## Extra multi-turn check (not one of the sample intents)

- "something spicy under 300", then "make it two": PASS
