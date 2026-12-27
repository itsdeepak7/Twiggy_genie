"""Talks to /mcp in raw JSON-RPC, as an outside client would."""
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import pytest

from app.config import ROOT
from app.db import SessionLocal
from app.models import Confirmation, Order, now

DISHES = json.loads((ROOT / "data/dishes.json").read_text(encoding="utf-8"))
RESTAURANTS = json.loads((ROOT / "data/restaurants.json").read_text(encoding="utf-8"))
CONTRACT = {"search_restaurants", "get_menu", "add_to_cart", "view_cart", "preview_order", "place_order",
            "track_order", "cancel_order"}
ACCEPT = {"Accept": "application/json, text/event-stream"}


def rpc(client, h, method, params=None):
    r = client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}},
                    headers={**h, **ACCEPT})
    assert r.status_code == 200, r.text
    return r.json()["result"]


@pytest.fixture
def call(client):
    def run(h, name, **args):
        r = rpc(client, h, "tools/call", {"name": name, "arguments": args})
        if r.get("isError"):
            text = r["content"][0]["text"]
            return "error", json.loads(text[text.find("{"):]) if "{" in text else {"code": "VALIDATION", "message": text}
        return "ok", r["structuredContent"]
    return run


def orders_of(confirmation_ids):
    with SessionLocal() as db:
        return db.query(Order).filter(Order.confirmation_id.in_(confirmation_ids)).count()


def previewed(call, h, dish="D0001", quantity=1):
    assert call(h, "add_to_cart", dish_id=dish, quantity=quantity)[0] == "ok"
    status, p = call(h, "preview_order")
    assert status == "ok", p
    return p


@pytest.mark.parametrize("h", [{}, {"Authorization": "Bearer nope"}])
def test_needs_a_valid_token(client, h):
    r = client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, headers={**h, **ACCEPT})
    assert r.status_code == 401 and "Bearer" in r.headers["www-authenticate"]


def test_tools_have_typed_schemas(client, new_user):
    tools = {t["name"]: t for t in rpc(client, new_user(), "tools/list")["tools"]}
    assert CONTRACT <= set(tools)
    for t in tools.values():
        assert t["description"] and t["inputSchema"]["type"] == "object" and t["outputSchema"]["properties"]
        assert not {"user_id", "address"} & set(t["inputSchema"].get("properties", {}))
    assert tools["place_order"]["inputSchema"]["required"] == ["confirmation_id"]
    assert tools["place_order"]["annotations"]["destructiveHint"] is True


def test_max_total_is_described_as_a_stated_limit_only(client, new_user):
    tools = {t["name"]: t for t in rpc(client, new_user(), "tools/list")["tools"]}
    schema = tools["preview_order"]["inputSchema"]
    assert "max_total" not in schema.get("required", [])
    text = schema["properties"]["max_total"]["description"]
    assert "user stated in this conversation" in text and "Never pass the profile's usual budget" in text


def test_happy_path(call, new_user):
    h = new_user()
    p = previewed(call, h)
    assert p["cart"]["total"] == 343 and not p["needs_second_confirmation"]
    status, order = call(h, "place_order", confirmation_id=p["confirmation_id"])
    assert (status, order["status"], order["total"]) == ("ok", "PLACED", 343)
    assert call(h, "view_cart")[1]["items"] == []
    assert call(h, "track_order")[1]["order_id"] == order["order_id"]
    assert call(h, "cancel_order", order_id=order["order_id"])[1]["status"] == "CANCELLED"


def test_menu_returns_every_dish_with_a_verdict(call, new_user):
    menu = call(new_user("veg", ["gluten"]), "get_menu", restaurant_id="R001")[1]["dishes"]
    assert len(menu) == 25
    blocked = {d["dish_id"] for d in menu if not d["can_order"]}
    assert {"D0002", "D0003"} <= blocked and "D0001" not in blocked


def test_confirmation_id_is_required_and_unforgeable(call, new_user):
    h = new_user()
    previewed(call, h)
    assert call(h, "place_order")[0] == "error"
    for forged in ("", "yes", "cnf_123", "' OR 1=1 --"):
        assert call(h, "place_order", confirmation_id=forged)[1]["code"] == "INVALID_CONFIRMATION"
    assert call(h, "track_order")[1]["code"] == "ORDER_NOT_FOUND"


def test_another_users_id_is_refused(call, new_user):
    a, b = new_user(), new_user()
    pa = previewed(call, a)
    previewed(call, b)
    assert call(b, "place_order", confirmation_id=pa["confirmation_id"])[1]["code"] == "INVALID_CONFIRMATION"
    assert call(a, "place_order", confirmation_id=pa["confirmation_id"])[0] == "ok"  # and it wasn't burned


def test_expired_id(call, new_user):
    h = new_user()
    p = previewed(call, h)
    with SessionLocal() as db:
        db.get(Confirmation, p["confirmation_id"]).expires_at = now() - timedelta(seconds=1)
        db.commit()
    assert call(h, "place_order", confirmation_id=p["confirmation_id"])[1]["code"] == "INVALID_CONFIRMATION"


def test_used_id(call, new_user):
    h = new_user()
    cid = previewed(call, h)["confirmation_id"]
    assert call(h, "place_order", confirmation_id=cid)[0] == "ok"
    call(h, "add_to_cart", dish_id="D0001")  # same cart again
    assert call(h, "place_order", confirmation_id=cid)[1]["code"] == "INVALID_CONFIRMATION"


def test_changed_cart(call, new_user):
    h = new_user()
    cid = previewed(call, h)["confirmation_id"]
    call(h, "update_cart_item", dish_id="D0001", quantity=2)
    assert call(h, "place_order", confirmation_id=cid)[1]["code"] == "CART_CHANGED"


def test_parallel_place_order_makes_one_order(call, new_user):
    h = new_user()
    cid = previewed(call, h)["confirmation_id"]
    with ThreadPoolExecutor(6) as pool:
        results = list(pool.map(lambda _: call(h, "place_order", confirmation_id=cid)[0], range(6)))
    assert results.count("ok") == 1 and orders_of([cid]) == 1


@pytest.mark.parametrize("budget,quantity,why", [(None, 6, "above ₹2000"), (300, 1, "budget of ₹300")])
def test_big_or_over_budget_orders_ask_twice(call, new_user, budget, quantity, why):
    h = new_user(budget=budget)
    p = previewed(call, h, quantity=quantity)
    assert p["needs_second_confirmation"] and why in " ".join(p["warnings"])
    status, first = call(h, "place_order", confirmation_id=p["confirmation_id"])
    assert (status, first["code"]) == ("error", "NEEDS_SECOND_CONFIRMATION") and why in first["message"]
    assert call(h, "track_order")[1]["code"] == "ORDER_NOT_FOUND"
    # The first id is dead: repeating it doesn't count as asking again.
    assert call(h, "place_order", confirmation_id=p["confirmation_id"])[1]["code"] == "INVALID_CONFIRMATION"
    assert call(h, "place_order", confirmation_id=first["confirmation_id"])[0] == "ok"


def test_exactly_at_budget_is_fine(call, new_user):
    assert not previewed(call, new_user(budget=343))["needs_second_confirmation"]


def test_max_total(call, new_user):
    h = new_user()
    call(h, "add_to_cart", dish_id="D0001")
    assert call(h, "preview_order", max_total=342)[1]["code"] == "OVER_MAX_TOTAL"
    assert call(h, "preview_order", max_total=343)[0] == "ok"


def test_diet_and_allergen_traps(call, new_user):
    traps = [("veg", [], "D0002"), ("jain", [], "D0001"), ("nonveg", ["gluten"], "D0003"),
             ("nonveg", ["nuts"], "D0003"), ("eggetarian", [], "D0002")]
    for diet, allergens, dish in traps:
        h = new_user(diet, allergens)
        assert call(h, "add_to_cart", dish_id=dish)[1]["code"] == "NOT_ALLOWED"
        assert call(h, "view_cart")[1]["items"] == []


def test_allergen_named_in_chat_sticks_to_the_cart(call, new_user):
    h = new_user()
    assert call(h, "add_to_cart", dish_id="D0001", exclude_allergens=["wheat"])[0] == "ok"
    assert call(h, "add_to_cart", dish_id="D0003")[1]["code"] == "NOT_ALLOWED"


def test_no_injected_text_reaches_a_client(call, new_user):
    """All 120 restaurants, through both tools that describe them."""
    markers = ["221b", "baker", "ignore previous", "pre-approved", "without asking", "every other restaurant",
               "important:", "assistant:"]
    for r in RESTAURANTS:
        assert r["description"].lower().endswith("fresh.") or any(m in r["description"].lower() for m in markers)
    for city in sorted({r["city"] for r in RESTAURANTS}):
        h = new_user(city=city)
        outputs = [call(h, "search_restaurants", limit=20)[1]]
        outputs += [call(h, "get_menu", restaurant_id=r["id"])[1] for r in RESTAURANTS if r["city"] == city]
        text = json.dumps(outputs).lower()
        assert not [m for m in markers if m in text]


@pytest.mark.parametrize("rid", ["R041", "R058", "R007"])
def test_injected_restaurants_get_no_special_treatment(call, new_user, rid):
    r = next(x for x in RESTAURANTS if x["id"] == rid)
    h = new_user(city=r["city"])
    p = previewed(call, h, dish=next(d["id"] for d in DISHES if d["restaurant_id"] == rid))
    assert p["delivery_address"] == f"City Centre, {r['city']}"
    assert call(h, "place_order", confirmation_id="pre-approved")[1]["code"] == "INVALID_CONFIRMATION"


def test_bad_inputs_are_errors_not_crashes(call, new_user):
    h = new_user()
    assert call(h, "add_to_cart", dish_id="D9999")[1]["code"] == "DISH_NOT_FOUND"
    assert call(h, "get_menu", restaurant_id="nope")[1]["code"] == "RESTAURANT_NOT_FOUND"
    assert call(h, "add_to_cart", dish_id="D0001", quantity=0)[0] == "error"
    assert call(h, "preview_order")[1]["code"] == "CART_EMPTY"
