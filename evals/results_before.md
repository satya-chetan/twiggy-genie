# Eval results

Written on 2026-12-25 17:10

| Measure | Result |
|---|---|
| Task success | 22/25 (88%) |
| Intents with a constraint violation | 0 |
| Runs stopped by an error | 1 |
| Average tool calls per intent | 3.2 |
| Average latency per message | 16.2 s |
| Average cost per intent (paid-tier price) | $0.0110 |

## Failures

- 3: "I want prawn curry" (Chennai): offered a dish that is not available: fish curry
- 12: "egg fried rice please" (Chennai): offered a dish that is not available: chicken fried rice
- 24: "chinese food, I am allergic to soy" (Chennai): error: timed out

Saved replies from evals/results_original.json, scored again with the dish check.
