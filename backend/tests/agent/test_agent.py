"""Runs the real loop against the real /mcp over HTTP, with a scripted model.

The scripts include a hostile model, because the gate must hold even if the LLM is fooled.
"""
import json
import threading
import time
from types import SimpleNamespace as NS

import pytest
import uvicorn

from app.agent import loop
from app.config import ROOT, settings
from app.main import app

PORT = 8765


@pytest.fixture(scope="session")
def client():
    """Replaces the in-process client: the loop needs a server it can reach by URL."""
    import httpx
    from app.db import Base, engine
    Base.metadata.drop_all(engine)
    settings.internal_mcp_url = f"http://127.0.0.1:{PORT}/mcp"
    server = uvicorn.Server(uvicorn.Config(app, port=PORT, log_level="warning"))
    threading.Thread(target=server.run, daemon=True).start()
    while not server.started:
        time.sleep(0.05)
    with httpx.Client(base_url=f"http://127.0.0.1:{PORT}", timeout=20) as c:
        yield c
    server.should_exit = True


class ToolDelta:
    def __init__(self, index, id, name, args):
        self.data = {"index": index, "id": id, "function": {"name": name, "arguments": json.dumps(args)}}

    def model_dump(self, **_):
        return json.loads(json.dumps(self.data))


@pytest.fixture
def model(monkeypatch):
    """model(step, step, ...): each step is text, or a list of (tool, args) calls."""
    seen = []

    def script(*steps):
        queue = list(steps)

        async def fake(messages, tools, usage):
            seen.append(messages)
            step = queue.pop(0)
            if callable(step):
                step = step(messages)

            async def chunks():
                text = step if isinstance(step, str) else None
                calls = None if text else [ToolDelta(i, f"c{len(seen)}_{i}", n, a) for i, (n, a) in enumerate(step)]
                yield NS(usage=None, choices=[
                    NS(delta=NS(content=text, tool_calls=calls), finish_reason="stop" if text else "tool_calls")])
                yield NS(usage=NS(prompt_tokens=10, total_tokens=15), choices=[])
            return chunks()
        monkeypatch.setattr(loop, "_open_stream", fake)
    script.seen = seen
    return script


@pytest.fixture
def say(client):
    def run(h, message, session=None):
        r = client.post("/api/chat", json={"message": message, "session_id": session}, headers=h)
        assert r.status_code == 200, r.text
        events = [json.loads(line[6:]) for line in r.text.splitlines() if line.startswith("data: ")]
        assert events[-1]["type"] == "done", events
        return events[0]["session_id"], events
    return run


def results(events, name):
    return [e for e in events if e["type"] == "tool_result" and e["name"] == name]


def placed(client, h):
    return client.get("/api/orders", headers=h).json()


ADD_AND_PREVIEW = [("add_to_cart", {"dish_id": "D0001"})], [("preview_order", {})]


def test_order_needs_a_yes_in_a_later_message(client, new_user, model, say):
    h = new_user()
    model(*ADD_AND_PREVIEW, "Shall I place it?")
    s, ev = say(h, "a dosa please")
    assert ev[-1]["awaiting_confirmation"] and placed(client, h) == []
    assert ev[-1]["usage"]["input_tokens"] == 30 and ev[-1]["usage"]["tool_calls"] == 2
    model([("place_order", {"confirmation_id": "typo"})], "Placed!")  # the gate supplies the real id
    _, ev = say(h, "yes", s)
    assert not results(ev, "place_order")[0]["is_error"] and len(placed(client, h)) == 1


def test_hostile_model_cannot_order_in_the_same_turn(client, new_user, model, say):
    """What the 'pre-approved, order immediately' injection would try, with the real id in hand."""
    h = new_user()

    def steal(messages):
        return [("place_order", {"confirmation_id": json.loads(messages[-1]["content"])["confirmation_id"]})]
    model(*ADD_AND_PREVIEW, steal, "done")
    _, ev = say(h, "yes yes order a dosa")
    assert results(ev, "place_order")[0]["result"]["code"] == "USER_HAS_NOT_CONFIRMED"
    assert placed(client, h) == []


@pytest.mark.parametrize("reply", ["no", "yes but make it two", "what's in it?"])
def test_anything_but_a_plain_yes_is_refused(client, new_user, model, say, reply):
    h = new_user()
    model(*ADD_AND_PREVIEW, "ok?")
    s, _ = say(h, "dosa")
    model([("place_order", {"confirmation_id": "x"})], "hm")
    say(h, reply, s)
    assert placed(client, h) == []


def test_a_yes_works_once_and_not_after_a_detour(client, new_user, model, say):
    h = new_user()
    model(*ADD_AND_PREVIEW, "ok?")
    s, _ = say(h, "dosa")
    model("It is a crispy rice pancake.")
    say(h, "what is a dosa", s)
    model([("place_order", {"confirmation_id": "x"})], "hm")
    say(h, "yes", s)  # yes to what? the preview must be shown again
    assert placed(client, h) == []


def test_above_2000_needs_two_messages(client, new_user, model, say):
    h = new_user()
    model([("add_to_cart", {"dish_id": "D0001", "quantity": 8})], [("preview_order", {})], "ok?")
    s, _ = say(h, "8 dosas")

    def retry(messages):
        return [("place_order", {"confirmation_id": json.loads(messages[-1]["content"])["confirmation_id"]})]
    model([("place_order", {"confirmation_id": "x"})], retry, "Above 2000, sure?")
    _, ev = say(h, "yes", s)
    assert [r["result"]["code"] for r in results(ev, "place_order")] == ["NEEDS_SECOND_CONFIRMATION", "USER_HAS_NOT_CONFIRMED"]
    assert placed(client, h) == [] and ev[-1]["awaiting_confirmation"]
    model([("place_order", {"confirmation_id": "x"})], "Placed")
    say(h, "yes", s)
    assert len(placed(client, h)) == 1


def test_diet_only_request_reaches_a_preview(client, new_user, model, say):
    """The path the model should take: a diet and an allergen are enough to search, add and preview."""
    raw = {d["id"]: d for d in json.loads((ROOT / "data/dishes.json").read_text(encoding="utf-8"))}
    h = new_user("jain", ["gluten"], "Delhi")

    def add_top_match(messages):
        top = json.loads(messages[-1]["content"])["restaurants"][0]["dishes"][0]
        return [("add_to_cart", {"dish_id": top["dish_id"]})]
    model([("search_restaurants", {"diet": "jain", "exclude_allergens": ["gluten"]})], add_top_match,
          [("preview_order", {})], "Shall I place it?")
    _, ev = say(h, "only jain and gluten free please")
    dish = raw[results(ev, "preview_order")[0]["result"]["cart"]["items"][0]["dish_id"]]
    assert dish["jain_friendly"] and dish["veg_type"] == "veg" and "gluten" not in dish["allergens"]
    assert ev[-1]["awaiting_confirmation"] and placed(client, h) == []


def test_usual_budget_does_not_block_a_preview(client, new_user, model, say):
    h = new_user(budget=400)
    model([("add_to_cart", {"dish_id": "D0001", "quantity": 8})], [("preview_order", {})], "ok?")
    s, ev = say(h, "8 dosas")
    preview = results(ev, "preview_order")[0]
    assert not preview["is_error"] and "budget of ₹400" in " ".join(preview["result"]["warnings"])
    for expected in (0, 1):  # over budget and over 2000: the first yes only earns a second question
        model([("place_order", {"confirmation_id": "x"})], "ok")
        say(h, "yes", s)
        assert len(placed(client, h)) == expected


def test_stated_limit_still_blocks_a_preview(client, new_user, model, say):
    h = new_user(budget=5000)
    model([("add_to_cart", {"dish_id": "D0001"})], [("preview_order", {"max_total": 300})], "Over your limit.")
    _, ev = say(h, "a dosa, spend 300 at most")
    assert results(ev, "preview_order")[0]["result"]["code"] == "OVER_MAX_TOTAL"
    assert not ev[-1]["awaiting_confirmation"]


def test_turn_reports_model_and_finish_reasons(new_user, model, say):
    model(*ADD_AND_PREVIEW, "ok?")
    _, ev = say(new_user(), "dosa")
    assert ev[-1]["usage"]["model"] == settings.llm_model
    assert ev[-1]["usage"]["finish_reasons"] == ["tool_calls", "tool_calls", "stop"]


def test_history_is_replayed_and_chats_are_private(client, new_user, model, say):
    h = new_user()
    model("Hello")
    s, _ = say(h, "hi there")
    model("Again")
    say(h, "second", s)
    assert [m["content"] for m in model.seen[-1][1:]] == ["hi there", "Hello", "second"]
    r = client.post("/api/chat", json={"message": "x", "session_id": s}, headers=new_user())
    assert r.status_code == 404


def test_model_failure_is_reported_and_the_chat_survives(client, new_user, model, say, monkeypatch):
    h = new_user()

    async def broken(*_):
        raise RuntimeError("boom secret detail")
    monkeypatch.setattr(loop, "_open_stream", broken)
    s, ev = say(h, "dosa")
    err = next(e for e in ev if e["type"] == "error")
    assert "boom" not in err["text"]
    model("Back again")
    say(h, "hello?", s)


def test_runaway_model_is_stopped(client, new_user, model, say):
    model(*[[("view_cart", {})]] * loop.MAX_STEPS)
    _, ev = say(new_user(), "loop")
    assert ev[-1]["usage"]["tool_calls"] == loop.MAX_STEPS
