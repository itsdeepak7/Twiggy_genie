"""Diet, allergen, city and opening rules. Every write path calls check_dish().

Pure functions: no database, no LLM. A prompt can't talk its way past them.
"""
import re
from dataclasses import dataclass, field

DIETS = ("veg", "jain", "eggetarian", "nonveg")
ALLOWED_VEG_TYPES = {
    "veg": {"veg"}, "jain": {"veg"}, "eggetarian": {"veg", "egg"}, "nonveg": {"veg", "egg", "nonveg"},
}
KNOWN_ALLERGENS = {"dairy", "egg", "gluten", "peanut", "shellfish", "soy", "tree_nut"}
SYNONYMS: dict[str, set[str]] = {
    "peanuts": {"peanut"}, "groundnut": {"peanut"}, "groundnuts": {"peanut"}, "moongphali": {"peanut"},
    "nut": {"peanut", "tree_nut"}, "nuts": {"peanut", "tree_nut"},
    "tree_nuts": {"tree_nut"}, "treenut": {"tree_nut"}, "treenuts": {"tree_nut"},
    "cashew": {"tree_nut"}, "cashews": {"tree_nut"}, "almond": {"tree_nut"}, "almonds": {"tree_nut"},
    "walnut": {"tree_nut"}, "walnuts": {"tree_nut"}, "pistachio": {"tree_nut"}, "pistachios": {"tree_nut"},
    "milk": {"dairy"}, "lactose": {"dairy"}, "paneer": {"dairy"}, "cheese": {"dairy"}, "curd": {"dairy"},
    "butter": {"dairy"}, "ghee": {"dairy"}, "cream": {"dairy"},
    "eggs": {"egg"}, "wheat": {"gluten"}, "maida": {"gluten"},
    "soya": {"soy"}, "soybean": {"soy"}, "soybeans": {"soy"}, "tofu": {"soy"},
    "prawn": {"shellfish"}, "prawns": {"shellfish"}, "shrimp": {"shellfish"}, "crab": {"shellfish"},
    "lobster": {"shellfish"}, "crustacean": {"shellfish"}, "seafood": {"shellfish", "fish"},
}


@dataclass(frozen=True)
class Eater:
    """Whoever will eat the dish: the account holder, or a friend in a group order."""
    diet: str
    allergens: frozenset[str] = field(default_factory=frozenset)


def normalize_diet(value: str) -> str:
    key = re.sub(r"[^a-z]", "", value.lower())
    key = {"vegetarian": "veg", "nonvegetarian": "nonveg", "eggitarian": "eggetarian"}.get(key, key)
    if key not in DIETS:
        raise ValueError(f"diet must be one of {', '.join(DIETS)}")
    return key


def normalize_allergens(values) -> list[str]:
    """Map everyday words to dataset labels. Unknown words are kept, never dropped."""
    out: set[str] = set()
    for value in values or []:
        key = re.sub(r"[^a-z]+", "_", str(value).lower()).strip("_")
        if key:
            out |= SYNONYMS.get(key, {key})
    return sorted(out)


def unverifiable(allergens) -> list[str]:
    """Allergens the dataset has no label for; we can only match them by dish name."""
    return sorted(set(allergens) - KNOWN_ALLERGENS)


def food_violations(eater: Eater, dish) -> list[str]:
    problems = []
    if dish.veg_type not in ALLOWED_VEG_TYPES[eater.diet]:
        problems.append(f"DIET: {dish.veg_type} dish, but the diet is {eater.diet}")
    elif eater.diet == "jain" and not dish.jain_friendly:
        problems.append("DIET: not Jain-friendly")
    problems += [f"ALLERGEN: contains {a}" for a in sorted(eater.allergens & set(dish.allergens))]
    name = dish.name.lower()
    problems += [f"ALLERGEN: name suggests {a}" for a in unverifiable(eater.allergens)
                 if a.replace("_", " ") in name]
    return problems


def check_dish(eater: Eater, city: str, dish, restaurant) -> list[str]:
    """Every reason this dish can't be ordered. An empty list means it can."""
    problems = food_violations(eater, dish)
    if not restaurant.is_open:
        problems.append("CLOSED: restaurant is not taking orders")
    if restaurant.city != city:
        problems.append(f"CITY: restaurant is in {restaurant.city}, delivery address is in {city}")
    return problems
