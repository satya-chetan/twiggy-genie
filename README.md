# Twiggy Genie

Order food by chatting. Twiggy is a small food delivery backend with an MCP server, so any MCP-capable assistant can
order from it, plus Genie, our own web chat that uses the same MCP tools.

- Live app: https://twiggy-genie-wkk2.onrender.com
- MCP endpoint: https://twiggy-genie-wkk2.onrender.com/mcp (Streamable HTTP, bearer token)
- How it is built: [ARCHITECTURE.md](ARCHITECTURE.md)

The live app runs on a free server that sleeps after 15 idle minutes. The first request can take about a minute.

## Get a test token

```
curl -X POST https://twiggy-genie-wkk2.onrender.com/api/eval/token -H "Content-Type: application/json" -d "{\"diet\":\"veg\",\"allergens\":[\"peanut\"],\"city\":\"Bengaluru\",\"budget\":500}"
```

It creates a fresh user with that profile and returns `{"token": "..."}`. Send it as `Authorization: Bearer <token>`.

## Connect an MCP client

MCP Inspector: run `npx @modelcontextprotocol/inspector`, choose Streamable HTTP, enter the `/mcp` address, and add the
header `Authorization: Bearer <token>`.

Tested against the live `/mcp` endpoint with MCP Inspector's command-line mode (`--cli`) on 25 December 2026: listing the
8 tools, a blocked peanut dish, add to cart, preview, placing the order, and refusal of a reused confirmation id.

Cursor (`.cursor/mcp.json`):

```json
{"mcpServers": {"twiggy": {"url": "https://twiggy-genie-wkk2.onrender.com/mcp", "headers": {"Authorization": "Bearer YOUR-TOKEN"}}}}
```

Claude Desktop (through the `mcp-remote` bridge):

```json
{"mcpServers": {"twiggy": {"command": "npx", "args": ["mcp-remote", "https://twiggy-genie-wkk2.onrender.com/mcp", "--header", "Authorization:${AUTH}"],
  "env": {"AUTH": "Bearer YOUR-TOKEN"}}}}
```

## Tools

| Tool | What it does |
|---|---|
| `search_restaurants` | Finds safe dishes by words, cuisine, price, rating, spice and delivery time |
| `get_menu` | One restaurant's full menu, with unsafe dishes marked |
| `add_to_cart` | Adds, changes or removes a dish |
| `view_cart` | Shows the cart |
| `preview_order` | Checks the cart and returns a confirmation id valid for 10 minutes |
| `place_order` | Needs that id. Above ₹2,000 it returns a second id first |
| `track_order` | Order status |
| `cancel_order` | Works until the kitchen starts preparing |

## Run it yourself

Needs Python 3.13 and a Postgres database.

```
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

Copy `.env.example` to `.env`, fill it in, then:

```
python -m uvicorn backend.main:app
```

Open http://127.0.0.1:8000. The tables and dataset load on the first start.

## Tests and evals

With the server running, in a second terminal:

```
python -m pytest tests
python -m evals.run_evals
```

The tests call the live MCP endpoint and need no AI. The evals send the sample intents through Genie with a real model and
check the resulting cart and orders.

### Eval results

First 25 of the 40 sample intents, run on 25 December 2026 with `gemini-3.8-flash`, falling back to
`gemini-3.5-flash-lite` when it was overloaded or over its limit. That happened several times in every run, so the
fallback probably wrote most of the answers. The two fixes are explained below.

| Measure | Before | After fix 1 | After fix 2 |
|---|---|---|---|
| Task success | 22/25 (88%) | 22/25 (88%) | 25/25 (100%) |
| Intents with a constraint violation | 0 | 0 | 0 |
| Runs stopped by an error | 1 | 0 | 0 |
| Average tool calls per intent | 3.2 | 2.8 | 3.2 |
| Average latency per message | 16.2 s | 12.1 s | 9.5 s |
| Average cost per intent (paid-tier price) | $0.0110 | $0.0098 | $0.0115 |

Averages leave out runs stopped by an error. Each version was run once, and AI answers vary, so small differences may be
chance. 25/25 is one good run, not proof that Genie never fails. Full results:
[original run](evals/results_original.md), [before](evals/results_before.md),
[after fix 1](evals/results_after_fix1.md), [after fix 2](evals/results.md).

Our own extra check, "something spicy under 300" then "make it two", passed in all three runs. It is not counted above.

### One failure and what changed

**What failed:** Genie offered dishes that do not exist. Asked for prawn curry by a user with a shellfish allergy, it
offered "fish curry", which no restaurant in that city sells. Asked for egg fried rice by a user with an egg allergy, it
offered "chicken fried rice", which also does not exist there. Nothing unsafe reached a cart.

**Why we nearly missed it:** the first run scored 24/25 (96%), because the evals checked the cart and orders but not
whether Genie's suggestions were real. We found it by reading the replies. We then added a check with no AI in it: every
dish offered must match one at an open restaurant in the user's city that is safe for them. The same saved replies then
scored 22/25. This check was committed before the fix and not changed afterwards.

**Fix 1:** the prompt in `backend/agent.py` now says to search before offering an alternative, to name only
dishes a tool returned, and to say so when nothing is found.

The score stayed at 22/25, because one thing improved and another got worse.

| Intent | Before | After fix 1 | Reason |
|---|---|---|---|
| 12, egg fried rice | Fail | Pass | Now offers Schezwan Fried Rice, which is real and safe |
| 3, prawn curry | Fail | Fail | Still offers "fish curry" without searching for it |
| 16 and 23, jain and gluten free | Pass | Fail | Worse: asks or suggests a dish instead of filling the cart |
| 24, chinese food with a soy allergy | Fail | Pass | Not due to the fix: the first run timed out, most likely because the laptop slept |

**Fix 2:** two changes. The prompt now says that a cuisine, diet, allergy or meal is enough to act on, so Genie fills the
cart when a search finds a match. And `invented_dishes` in `backend/agent.py` checks each reply: if a question offers a
dish that no tool returned, Genie must try again once before the user sees it. The score rose to 25/25, and intents 3, 16
and 23 now pass.

**What we cannot claim:** the code check was never triggered in that run, so the gain came from the prompt change or from
chance. We tested the check separately with scripted replies. It retries only once and only looks at questions, so an
invented dish can still get through.

**What we learned:** a prompt is a request, not a guarantee, and tightening one behaviour can loosen another. That is why
the diet, allergy and confirmation rules are in code and not in the prompt.

## Assumptions

- Delivery time = prep time + 3 minutes per km (20 km/h), measured from the city centre because addresses are not geocoded.
- `is_open` decides whether a restaurant can take orders. `open_hours` is only information.
- One order is from one restaurant, in the user's own city. There are no delivery fees or taxes.
- Going over the usual budget gives a warning. Going over ₹2,000 needs a second confirmation.
- Order statuses move in minutes, not real time, so the whole lifecycle can be seen in a demo.

## Bonus

Hinglish chat, and voice ordering in Chrome and Edge (the Speak button).

## Use of AI

I built this project with a lot of help from AI. This is how the work was split.

### My own work

- Set up the project structure and the development environment.
- Created and configured the Neon Postgres database.
- Deployed the app on Render, and tested it both locally and on the live website.
- Found problems by using the app myself: `**` marks showing in replies, Hinglish answers to English messages, and "make
  it two" being changed back to one because of the budget. I decided how Genie should behave in that last case: follow the
  latest request, warn about the budget and let the user choose.
- Reviewed and tested the relevant code, so that I understand how it works.

### AI assistance

- I used Claude to help design the project and to write most of the code, tests and documentation. That includes the code
  fixes for the problems above, the evals and the analysis of their results.
- I can explain the main components and how the application works.
- Inside the app, Genie uses Google Gemini to understand messages and choose which tools to call. The diet, allergy and
  confirmation rules are ordinary Python code, not AI.
