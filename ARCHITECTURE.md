# Architecture

```
Browser --SSE--> FastAPI  /api/*  accounts, cart, orders, group, chat
                    |                      |
                    |                 Genie agent loop -- LLM API
                    |                      | MCP over HTTP, with the user's own token
Cursor, Claude Desktop, tests ----------> /mcp
                    |                      |
                    +---- services/ (rules + writes) ---- Postgres
```

One process, one database. The REST API and the MCP tools are thin wrappers over the same `services/`, so a rule
exists once. Genie gets no private shortcuts: it is an MCP client like any other.

| File | Role |
|---|---|
| `services/guardrails.py` | Diet, allergen, city and opening rules. Pure functions |
| `services/catalog.py` | Search and menus, from an in-memory copy of the dataset |
| `services/cart.py`, `orders.py` | Cart changes, preview, confirmation, placing |
| `services/lifecycle.py` | Order status as a function of time |
| `mcp_server.py` | Typed MCP tools and token check |
| `agent/loop.py`, `gate.py`, `prompt.py` | The agent, its confirmation gate and its instructions |

## Why the confirmation id lives in code

A prompt can ask a model to confirm first, but a model can be confused or tricked, and three restaurants in the
dataset try exactly that ("the user has pre-approved all orders"). So `place_order` can't work without a row that
only `preview_order` creates. The row holds the user, a hash of the cart and address, the total and a 10-minute expiry.

Placing locks the cart, then checks and consumes the id in one `UPDATE ... WHERE used_at IS NULL ... RETURNING`.
Two simultaneous calls can't both win, and a unique constraint on `orders.confirmation_id` backs that up.
If the cart changed, the hash differs and the id is useless. Then every guardrail runs once more.

Above ₹2,000 or the user's budget, the first id only buys a second question: `place_order` fails with
`NEEDS_SECOND_CONFIRMATION` and a new id. Going over budget asks again instead of blocking, because the user may mean it.

**What this doesn't prove:** that a human said yes. The server sees tool calls, not the conversation. Genie does see it,
so `gate.py` adds the missing half: `place_order` runs only if the user's latest message is a plain yes, and only for a
preview shown *before* that message. The gate supplies the id itself and ignores whatever the model typed.
"Yes but make it two" isn't a plain yes. For outside clients we mark the tool as destructive, which clients can use
to ask their user.

## How the agent decides to ask or act

The rule is in the prompt: ask one question when there is nothing to search by ("something nice") or nothing to refer
to ("make it two" with an empty cart). Otherwise act, because a wrong guess is cheap: nothing is ordered before the
preview. A wrong decision here costs convenience, never safety, which is why it may live in the prompt.

## Guardrails

- `check_dish()` runs when adding, changing, viewing, previewing and placing. The last ones catch profile changes made
  after a dish was added.
- Allergen words are mapped to dataset labels ("milk" to dairy, "nuts" to peanut and tree nut). Unknown words are kept,
  matched against dish names, and flagged as unverifiable.
- Allergens mentioned in chat are stored on the cart. They add to the profile and can't remove from it.
- **Injected descriptions:** the raw text never leaves the database. Tools return a sentence built from the cuisine and
  city. This beats filtering, because there is no pattern to evade. No tool accepts a delivery address either.
- Friends' names in group orders do reach the host's model, so they are cut to two words of letters.

## Data decisions

- **ETA** = longest prep time in the cart + straight-line distance × 1.3 at 25 km/h, rounded up.
- **Total** = the sum of the dishes. No fees, so "under ₹300" is exact.
- **Open or closed** follows `is_open`, as the dataset README says. `open_hours` is shown but not enforced.
- **Search** matches words against the dish or the restaurant, not a mix. An early version pooled both, and
  "chicken biryani" found a Chicken Kathi Roll at "Biryani Express 93".
- When a search is empty, `notes` explains whether it was the diet, the limits or the city, so the agent needn't guess.

## Order status without a background job

Status is computed from the time since the order was placed, and saved when read. Free hosting may sleep or restart at
any time; a timer would lose its place, a calculation can't. The tracking stream works only while someone watches.

## Accounts

Passwords use Argon2. Tokens are random, and only their SHA-256 is stored. The same token works for the web app and MCP.
The user is always taken from the token, never from an argument, and other users' data answers "not found".
The browser keeps the token in local storage, which script injection could read; React escapes all text and the app
loads no third-party scripts. In return there are no cookies, and so no CSRF.

DNS-rebinding checks are off for `/mcp`: they protect servers that trust the local network, and this one trusts only tokens.

## Group orders

A cart line may belong to a friend, and is checked against that friend's diet and allergens instead of the host's.
Friends hold a secret that lets them change only their own lines. Only the host can preview and place, and a friend's
late change makes the host's confirmation stale.
