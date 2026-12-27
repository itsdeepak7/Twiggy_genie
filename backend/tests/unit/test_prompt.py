"""The prompt can't be proven to work without a real model; the evals do that.

These tests only stop the two rules behind past eval failures from being dropped by accident.
"""
from types import SimpleNamespace as NS

from app.agent.prompt import system_prompt


def prompt(**changes):
    user = {"diet": "jain", "allergens": ["gluten"], "budget": 400, "city": "Delhi", "address": "City Centre"}
    return " ".join(system_prompt(NS(**{**user, **changes})).split())


def test_diet_or_allergen_alone_is_enough_to_act():
    text = prompt()
    assert "A diet or allergen on its own means any dish that fits it will do" in text
    assert "do not stop after a successful search" in text
    assert "The profile's own diet and allergens don't count" in text  # vague requests still get a question


def test_dietary_claims_need_menu_data():
    assert "only if its veg_type, jain_friendly or allergens in a tool result say so" in prompt()


def test_usual_budget_is_not_a_limit():
    text = prompt()
    assert "Usual budget: ₹400" in text
    assert "max_total is only for a spending limit the user stated in this conversation" in text
    assert "Never pass it as max_total" in text
    assert "Usual budget: not set" in prompt(budget=None)
