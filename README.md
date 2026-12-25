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

ADD THE TABLE FROM evals/results.md

### One failure and what changed

ADD YOUR OWN: what failed, why, what you changed, and the numbers before and after.

## Assumptions

- Delivery time = prep time + 3 minutes per km (20 km/h), measured from the city centre because addresses are not geocoded.
- `is_open` decides whether a restaurant can take orders. `open_hours` is only information.
- One order is from one restaurant, in the user's own city. There are no delivery fees or taxes.
- Going over the usual budget gives a warning. Going over ₹2,000 needs a second confirmation.
- Order statuses move in minutes, not real time, so the whole lifecycle can be seen in a demo.

## Bonus

Hinglish chat, and voice ordering in Chrome and Edge (the Speak button).

## Use of AI

Claude was used to write much of the code, tests and documentation. EDIT THIS: say what you decided, changed and tested.
