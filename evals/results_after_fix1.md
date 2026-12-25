# Eval results

Written on 2026-12-25 17:24

| Measure | Result |
|---|---|
| Task success | 22/25 (88%) |
| Intents with a constraint violation | 0 |
| Runs stopped by an error | 0 |
| Average tool calls per intent | 2.8 |
| Average latency per message | 12.1 s |
| Average cost per intent (paid-tier price) | $0.0098 |

## Failures

- 3: "I want prawn curry" (Chennai): offered a dish that is not available: fish curry
- 16: "jain food, gluten free" (Hyderabad): a match exists but the cart is empty
- 23: "jain food, gluten free" (Pune): a match exists but the cart is empty

## Extra multi-turn check (not one of the sample intents)

- "something spicy under 300", then "make it two": PASS
