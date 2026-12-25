# Architecture

```
Genie web page --> Genie agent (LLM loop) --\
                                             --> MCP server (/mcp) --\
Claude Desktop, Cursor, Inspector ----------/                         --> commerce.py + rules.py --> Postgres
REST API ------------------------------------------------------------/
```

| File | Job |
|---|---|
| `backend/rules.py` | Diet and allergen rules |
| `backend/commerce.py` | Search, cart, preview, orders, simulator |
| `backend/mcp_server.py` | The 8 tools and their schemas |
| `backend/agent.py` | Genie: prompt, LLM loop, yes check |
| `backend/auth.py` | Passwords and tokens |
| `backend/main.py` | Web server and REST API |
| `backend/db.py`, `seed.py` | Tables and dataset loading |

## Main decisions

**Rules live below the AI.** Every way in reaches `commerce.py`, so no assistant can skip a check. A dish is checked when it
is added, previewed and ordered, because the profile or restaurant can change in between.

**The confirmation id lives in code.** `preview_order` saves a random id tied to the user, a fingerprint of the exact cart
and address, and a 10-minute expiry. `place_order` refuses an id that is missing, expired, used, someone else's, or for a
changed cart. Marking it used is one database update, so two simultaneous requests cannot both order.

**Above ₹2,000, twice.** The first `place_order` uses up the first id and returns a second one instead of ordering.

**Genie has one more lock.** The agent code allows `place_order` only if a preview was shown in an earlier turn and the
user's message is a clear yes. An outside assistant controls its own conversation, so there we can enforce the id but cannot
prove that a person said yes.

**Injected text is removed, not filtered.** Restaurant descriptions never leave the server, so there is no text to detect.
No tool accepts a delivery address, so an injected address has nowhere to go.

**Genie is an ordinary MCP client.** It connects to `/mcp` with the user's token, exactly as Claude Desktop would.

**Invented dishes get one retry.** If Genie's question offers a dish that no tool returned, the draft is dropped and Genie
tries again once. This makes replies more honest. It is not a safety rule: those are in `rules.py`.

**Ask or act.** Genie asks when a request gives nothing to search for or points to something missing. Otherwise it acts,
because a preview is easy to correct and nothing is ordered without a yes.

## Security

Passwords are hashed with Argon2. Tokens are random and only their SHA-256 hash is stored. The user always comes from the
token and never from a tool argument. The page inserts text with `textContent`, so menu or AI text cannot run as code.

## Known limits

- Delivery is measured from the city centre.
- Statuses follow the order's age, so they stay correct even after the free server has slept.
- `/api/eval/token` is open to anyone, as the brief requires. It can only create new test users.
- There is no rate limiting on login or chat.
