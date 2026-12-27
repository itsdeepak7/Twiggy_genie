import json
from datetime import datetime, timedelta, timezone
from itertools import product
from types import SimpleNamespace as NS

import pytest

from app.agent.gate import Gate, is_yes
from app.agent.loop import _merge_tool_deltas, _simplify
from app.config import ROOT
from app.services.eta import distance_km, eta_minutes
from app.services.guardrails import (KNOWN_ALLERGENS, Eater, check_dish, normalize_allergens, normalize_diet)
from app.services.lifecycle import status_at

DISHES = [NS(**d) for d in json.loads((ROOT / "data/dishes.json").read_text(encoding="utf-8"))]
OPEN = NS(is_open=True, city="Pune")


@pytest.mark.parametrize("diet,allergen", list(product(
    ["veg", "jain", "eggetarian", "nonveg"], sorted(KNOWN_ALLERGENS))))
def test_every_dish_against_every_profile(diet, allergen):
    """Restates the rules independently and compares them on all 3,000 dishes."""
    for d in DISHES:
        diet_ok = {"veg": d.veg_type == "veg", "jain": d.veg_type == "veg" and d.jain_friendly,
                   "eggetarian": d.veg_type != "nonveg", "nonveg": True}[diet]
        expected = diet_ok and allergen not in d.allergens
        assert (not check_dish(Eater(diet, frozenset([allergen])), "Pune", d, OPEN)) == expected, d.id


def test_closed_and_other_city_are_blocked():
    d, eater = DISHES[0], Eater("nonveg")
    assert check_dish(eater, "Pune", d, NS(is_open=False, city="Pune"))[0].startswith("CLOSED")
    assert check_dish(eater, "Delhi", d, OPEN)[0].startswith("CITY")


def test_allergen_words():
    assert normalize_allergens(["Peanuts", " MILK "]) == ["dairy", "peanut"]
    assert normalize_allergens(["nuts"]) == ["peanut", "tree_nut"]
    assert normalize_allergens(["tree nut", "tree-nuts"]) == ["tree_nut"]
    assert normalize_allergens(["sesame", ""]) == ["sesame"]  # unknown words are kept


def test_unknown_allergen_matches_dish_name():
    fish = next(d for d in DISHES if d.name.startswith("Fish Fry"))
    assert check_dish(Eater("nonveg", frozenset(["fish"])), "Pune", fish, OPEN)


def test_diet_words():
    assert [normalize_diet(x) for x in ("Vegetarian", "non-veg", "JAIN")] == ["veg", "nonveg", "jain"]
    with pytest.raises(ValueError):
        normalize_diet("keto")


def test_eta():
    assert distance_km(12.0, 77.0, 12.0, 77.0) == 0
    assert distance_km(12.0, 77.0, 13.0, 77.0) == pytest.approx(111.2, abs=0.1)
    assert eta_minutes(10, 0) == 10
    assert eta_minutes(10, 5) == 26  # 5 km x 1.3 / 25 km/h = 15.6 min, rounded up


def test_lifecycle():
    t0 = datetime(2026, 1, 1, tzinfo=timezone.utc)
    seen = [status_at(t0, None, t0 + timedelta(seconds=s), 30) for s in (0, 29, 30, 60, 90, 120, 99999)]
    assert seen == ["PLACED", "PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED", "DELIVERED"]
    assert status_at(t0, t0, t0 + timedelta(days=1), 30) == "CANCELLED"


@pytest.mark.parametrize("text", ["yes", "Yes!", "ok place it", "haan kar do", "yes please, go ahead", "ji haan",
                                  "theek hai", "हाँ", "confirm", "sure, order it"])
def test_yes(text):
    assert is_yes(text)


@pytest.mark.parametrize("text", ["no", "yes but make it two", "ok wait", "don't place it", "do not order it",
                                  "nahi", "haan lekin paneer mat", "yes?", "what is in it", "", "make it two",
                                  "ok add a dessert", "yes, no peanuts", "cancel", "नहीं"])
def test_not_yes(text):
    assert not is_yes(text)


def test_gate_only_approves_what_was_shown_before_the_message():
    gate = Gate("cnf_old", "yes")
    gate.next_pending = "cnf_made_this_turn"
    assert gate.take_approval() == "cnf_old"
    assert gate.take_approval() is None  # one yes, one order
    assert Gate(None, "yes").take_approval() is None
    assert Gate("cnf_old", "tell me more").take_approval() is None


class Delta:
    def __init__(self, **d): self.d = d
    def model_dump(self, **_): return json.loads(json.dumps(self.d))


def test_stream_deltas_are_joined_and_extras_kept():
    calls = []
    _merge_tool_deltas(calls, [Delta(index=0, id="a", function={"name": "x", "arguments": '{"q"'},
                                     extra_content={"google": {"thought_signature": "s"}})])
    _merge_tool_deltas(calls, [Delta(index=0, function={"arguments": ":1}"})])
    _merge_tool_deltas(calls, [Delta(index=0, id="b", function={"name": "y", "arguments": "{}"})])  # reused index
    assert [(c["id"], c["function"]["arguments"]) for c in calls] == [("a", '{"q":1}'), ("b", "{}")]
    assert calls[0]["extra_content"]["google"]["thought_signature"] == "s"


def test_simplify_schema():
    out = _simplify({"type": "object", "title": "T", "properties": {
        "title": {"anyOf": [{"type": "string"}, {"type": "null"}], "default": None, "title": "Title"}}})
    assert out == {"type": "object", "properties": {"title": {"type": "string"}}}
