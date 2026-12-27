# Twiggy Genie

Order food from any AI assistant. Three pieces in one service:

- **Twiggy Commerce API**: search, menus, carts, orders and a status simulator.
- **Twiggy MCP server** at `/mcp`: Streamable HTTP, one bearer token per user.
- **Genie**: a web agent that orders through the same MCP tools, with voice, Hinglish and group orders.

How it works and why: [ARCHITECTURE.md](ARCHITECTURE.md).

**Live:** _added after deployment_

## Get a test token

```bash
curl -X POST $URL/api/eval/token -H 'Content-Type: application/json' \
  -d '{"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500}'
# {"token": "twg_..."}
```

Each call creates a new user with that profile, delivering to the city centre. `diet` is `veg`, `jain`,
`eggetarian` or `nonveg`. In the web app, use "Use Twiggy from another assistant" to copy your own token.

## Connect an MCP client

**MCP Inspector**

```bash
npx @modelcontextprotocol/inspector --cli $URL/mcp --transport http \
  --header "Authorization: Bearer $TOKEN" --method tools/list
```

**Cursor** (`.cursor/mcp.json`)

```json
{"mcpServers": {"twiggy": {"url": "https://YOUR-HOST/mcp", "headers": {"Authorization": "Bearer twg_..."}}}}
```

**Claude Desktop** (`claude_desktop_config.json`), through the `mcp-remote` bridge because it needs a custom header

```json
{"mcpServers": {"twiggy": {"command": "npx", "args": ["-y", "mcp-remote", "https://YOUR-HOST/mcp",
  "--header", "Authorization:${AUTH}"], "env": {"AUTH": "Bearer twg_..."}}}}
```

### Tools

| Tool | What it does |
|---|---|
| `search_restaurants` | Open restaurants in the user's city with dishes that are safe for them. Says why when nothing is found |
| `get_menu` | All dishes of a restaurant, each with `can_order` and `blocked_reasons` |
| `add_to_cart` | Refused if the dish breaks the diet or allergens, or the restaurant is closed |
| `update_cart_item` | Set an exact quantity; 0 removes. Our addition, for "make it two" and swaps |
| `view_cart` | Items, total, ETA |
| `preview_order` | Checks everything and returns a `confirmation_id`. Places nothing |
| `place_order` | Needs that id. Above ₹2,000 or the user's budget it asks for a second confirmation |
| `track_order` / `cancel_order` | Cancelling works only while PLACED or ACCEPTED |

## Run it locally

Needs Python 3.12, Node 24 and Docker.

```bash
docker run -d --name genie-pg -p 127.0.0.1:55432:5432 -e POSTGRES_USER=genie -e POSTGRES_PASSWORD=genie postgres:17-alpine
cp .env.example .env                       # then add LLM_API_KEY
python -m venv venv && . venv/bin/activate # Windows: venv\Scripts\activate
pip install -r backend/requirements-dev.txt
(cd frontend && npm ci && npm run build)
cd backend && uvicorn app.main:app         # http://127.0.0.1:8000
```

The database is created and seeded on first start.

## Tests

```bash
for s in unit api mcp agent; do docker exec genie-pg createdb -U genie test_$s; done   # once
bash backend/run_tests.sh   # four suites in parallel, a few seconds
```

No LLM key needed: the agent suite uses a scripted model, including a hostile one that tries to order on its own.

## Evals

```bash
python evals/run.py --url http://127.0.0.1:8000 --workers 4
```

Runs all 40 sample intents plus 9 cases of our own (multi-turn edits, Hinglish, injections, over-budget orders)
against a live server and a real model. Scoring is done in code from the tool trace, the orders and the raw dataset;
it shares no code with the app's guardrails, and no LLM judges the results.

Many sample intents can't be satisfied: every Chinese dish contains soy, and some cities have no biryani or dessert
restaurants. For those, success means saying so honestly and ordering nothing. They are reported separately.

### Results

_Not run yet: waiting for an LLM key._

## Deploy

`render.yaml` describes one free Docker service. Set `DATABASE_URL` (Neon), `LLM_API_KEY` and `PUBLIC_URL`
in the Render dashboard, and point an uptime monitor at `/healthz` every 10 minutes so the service doesn't sleep.
`/healthz` deliberately never touches the database, so Neon can still suspend and stay within its free compute hours.

## Known limits

- An outside MCP client could call `place_order` right after `preview_order` without asking its user.
  The server can't see that conversation. Genie closes this gap for its own users; see ARCHITECTURE.md.
- Allergens that the dataset doesn't label (sesame, fish...) can only be matched by dish name. The tools say so.
- Rate limits are in memory, so they assume one instance.
- Voice uses the browser's speech engine: input works in Chrome, Edge and Safari.
