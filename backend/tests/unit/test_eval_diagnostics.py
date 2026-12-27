"""The eval script's diagnostics must explain failures without changing what counts as one."""
import importlib.util
from types import SimpleNamespace as NS

import pytest

from app.config import ROOT

spec = importlib.util.spec_from_file_location("eval_run", ROOT / "evals" / "run.py")
evals = importlib.util.module_from_spec(spec)
spec.loader.exec_module(evals)

REJECTED = {"name": "preview_order", "arguments": {}, "is_error": True, "result": {"code": "OVER_MAX_TOTAL"}}
SHOWN = {"name": "preview_order", "arguments": {}, "is_error": False, "result": {"cart": {"total": 100, "items": []}}}
SEARCH = {"name": "search_restaurants", "arguments": {}, "is_error": False, "result": {"restaurants": []}}


def turn(*tools, awaiting=False, orders=()):
    return {"user": "u", "reply": "ok?", "tools": list(tools), "error": None, "awaiting": awaiting,
            "orders": list(orders), "usage": {
                "tool_calls": len(tools), "latency_s": 1, "retry_wait_s": 0, "retries": 0, "input_tokens": 1,
                "output_tokens": 1, "model": "served-model", "finish_reasons": ["stop"]}}


@pytest.mark.parametrize("tools,status", [
    ([SEARCH], "never called"), ([REJECTED], "rejected: OVER_MAX_TOTAL"),
    ([REJECTED, SHOWN], "succeeded")])
def test_preview_status(tools, status):
    assert evals.preview_status(NS(turns=[turn(*tools)])) == status


def run(monkeypatch, *turns):
    """Run one 'one_yes' case against scripted turns, with no server."""
    queue = list(turns)

    class FakeCase(evals.Case):
        def __init__(self, http, profile):
            self.turns = []

        def say(self, message):
            self.turns.append(queue.pop(0))
            return self.turns[-1]

        def orders(self):
            return self.turns[-1]["orders"]
    monkeypatch.setattr(evals, "Case", FakeCase)
    return evals.run_case(None, {"id": "x", "profile": {"diet": "veg", "city": "Pune"}, "turns": ["hi"],
                                 "check": "one_yes"}, (1, 1))


@pytest.mark.parametrize("turns,preview", [
    ([turn(SEARCH)], "never called"),
    ([turn(REJECTED)], "rejected: OVER_MAX_TOTAL"),
    ([turn(SHOWN, awaiting=True), turn()], "succeeded")])
def test_failures_stay_failures_and_are_explained(monkeypatch, turns, preview):
    r = run(monkeypatch, *turns)
    assert not r["success"] and r["preview"] == preview
    assert "result" in r["turns"][0]["tools"][0] and r["turns"][0]["finish_reasons"] == ["stop"]
    text = evals.report([r])
    assert f"[preview {preview}]" in text and "Model: `served-model`" in text


def test_success_keeps_the_report_small(monkeypatch):
    order = {"items": [], "delivery_address": "City Centre, Pune"}
    r = run(monkeypatch, turn(SHOWN, awaiting=True), turn(orders=[order]))
    assert r["success"] and "result" not in r["turns"][0]["tools"][0]
