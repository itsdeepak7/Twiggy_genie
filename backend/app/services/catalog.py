"""Restaurants and dishes, cached in memory: they never change after seeding."""
import re
from difflib import get_close_matches
from functools import lru_cache

from sqlalchemy import select

from ..db import SessionLocal
from ..errors import TwiggyError
from ..models import Dish, Restaurant, User
from ..schemas import DishOut, RestaurantOut, SearchOut
from .eta import distance_km, eta_minutes
from .guardrails import Eater, check_dish, food_violations, normalize_allergens, normalize_diet, unverifiable

FILLER = {"a", "an", "the", "some", "something", "food", "foods", "dish", "dishes", "order", "please", "for",
          "me", "from", "with", "and", "or", "restaurant", "restaurants", "meal", "cuisine", "get", "want", "i"}
DISHES_PER_RESTAURANT = 5


class Catalog:
    def __init__(self, restaurants: list[Restaurant], dishes: list[Dish]):
        self.restaurants = {r.id: r for r in restaurants}
        self.dishes = {d.id: d for d in dishes}
        self.menus: dict[str, list[Dish]] = {r.id: [] for r in restaurants}
        for d in sorted(dishes, key=lambda d: d.id):
            self.menus[d.restaurant_id].append(d)

    def restaurant(self, restaurant_id: str) -> Restaurant:
        found = self.restaurants.get(restaurant_id.strip().upper())
        if not found:
            raise TwiggyError("RESTAURANT_NOT_FOUND", f"No restaurant with id {restaurant_id[:20]!r}.",
                              "Use search_restaurants to find a valid restaurant_id.")
        return found

    def dish(self, dish_id: str) -> Dish:
        found = self.dishes.get(dish_id.strip().upper())
        if not found:
            raise TwiggyError("DISH_NOT_FOUND", f"No dish with id {dish_id[:20]!r}.",
                              "Use search_restaurants or get_menu to find a valid dish_id.")
        return found


@lru_cache(maxsize=1)
def catalog() -> Catalog:
    with SessionLocal() as db:
        return Catalog(list(db.scalars(select(Restaurant))), list(db.scalars(select(Dish))))


def eater_for(user: User, extra_allergens=()) -> Eater:
    return Eater(user.diet, frozenset(user.allergens) | frozenset(normalize_allergens(extra_allergens)))


def _km(user: User, r: Restaurant) -> float:
    return distance_km(user.lat, user.lng, r.lat, r.lng)


def dish_out(d: Dish, r: Restaurant, user: User, eater: Eater) -> DishOut:
    problems = check_dish(eater, user.city, d, r)
    return DishOut(dish_id=d.id, name=d.name, price=d.price, veg_type=d.veg_type, jain_friendly=d.jain_friendly,
                   spice_level=d.spice_level, allergens=d.allergens, rating=d.rating, prep_minutes=d.prep_minutes,
                   eta_minutes=eta_minutes(d.prep_minutes, _km(user, r)),
                   can_order=not problems, blocked_reasons=problems)


def restaurant_out(r: Restaurant, user: User, dishes: list[DishOut]) -> RestaurantOut:
    # The stored description is untrusted (some contain prompt injections), so it is
    # never returned. This sentence is built only from fields we control.
    return RestaurantOut(restaurant_id=r.id, name=r.name, city=r.city, cuisine=r.cuisine,
                         description=f"{r.cuisine} restaurant in {r.city}.", rating=r.rating,
                         price_band=r.price_band, is_open=r.is_open, open_hours=r.open_hours,
                         distance_km=round(_km(user, r), 1), dishes=dishes)


def menu(user: User, restaurant_id: str, extra_allergens=()) -> RestaurantOut:
    c = catalog()
    r = c.restaurant(restaurant_id)
    eater = eater_for(user, extra_allergens)
    return restaurant_out(r, user, [dish_out(d, r, user, eater) for d in c.menus[r.id]])


def _words(text: str) -> set[str]:
    """Lower-case words with a simple plural strip, so 'biryanis' matches 'Biryani'."""
    return {w[:-1] if len(w) > 3 and w.endswith("s") else w for w in re.findall(r"[a-z0-9]+", text.lower())}


def _matches(wanted: set[str], d: Dish, r: Restaurant) -> bool:
    """Match a dish, a restaurant, or 'dish at restaurant' when the full name is given.

    Dish and restaurant words are not simply pooled: 'chicken biryani' must not find
    the Chicken Kathi Roll sold at 'Biryani Express'.
    """
    dish, place = _words(f"{d.name} {r.cuisine}"), _words(r.name)
    return wanted <= dish or wanted <= place or (place <= wanted and wanted - place <= dish)


def search(user: User, *, query: str = "", cuisine: str | None = None, diet: str | None = None,
           max_price: int | None = None, min_rating: float | None = None, max_eta_minutes: int | None = None,
           min_spice: int | None = None, max_spice: int | None = None, exclude_allergens=(),
           sort_by: str = "rating", limit: int = 5) -> SearchOut:
    c = catalog()
    eater = eater_for(user, exclude_allergens)
    also_diet = Eater(normalize_diet(diet)) if diet else None  # an extra filter; the profile still applies
    words = _words(query) - _words(" ".join(FILLER))
    if "spicy" in words:
        words.discard("spicy")
        min_spice = max(min_spice or 0, 3)
    cuisine_words = _words(cuisine or "")

    found: dict[str, list[DishOut]] = {}
    unsafe = total = 0
    closed: set[str] = set()
    for r in c.restaurants.values():
        if r.city != user.city or not cuisine_words <= _words(r.cuisine):
            continue
        for d in c.menus[r.id]:
            if not _matches(words, d, r):
                continue
            eta = eta_minutes(d.prep_minutes, _km(user, r))
            if ((max_price is not None and d.price > max_price)
                    or (min_rating is not None and d.rating < min_rating)
                    or (max_eta_minutes is not None and eta > max_eta_minutes)
                    or (min_spice is not None and d.spice_level < min_spice)
                    or (max_spice is not None and d.spice_level > max_spice)):
                continue
            if food_violations(eater, d) or (also_diet and food_violations(also_diet, d)):
                unsafe += 1
            elif not r.is_open:
                closed.add(r.name)
            else:
                found.setdefault(r.id, []).append(dish_out(d, r, user, eater))
                total += 1

    sort_key = {"rating": lambda d: (-d.rating, d.price), "price": lambda d: (d.price, -d.rating),
                "eta": lambda d: (d.eta_minutes, -d.rating)}[sort_by]
    for dishes in found.values():
        dishes.sort(key=sort_key)
    ranked = sorted(found.items(), key=lambda kv: sort_key(kv[1][0]))[:limit]

    notes = []
    if closed:
        notes.append(f"Closed right now, so not shown: {', '.join(sorted(closed))}.")
    if unverifiable(eater.allergens):
        notes.append("The menu data has no label for these allergens, so safety can't be verified: "
                     + ", ".join(unverifiable(eater.allergens)) + ". Tell the user.")
    if not found:
        notes += _explain_empty(c, user, eater, query, words, cuisine_words, unsafe)
    return SearchOut(restaurants=[restaurant_out(c.restaurants[rid], user, ds[:DISHES_PER_RESTAURANT])
                                  for rid, ds in ranked],
                     total_matching_dishes=total, hidden_unsafe_dishes=unsafe, notes=notes)


def _explain_empty(c, user, eater, query, words, cuisine_words, unsafe) -> list[str]:
    """Say why nothing matched, so the agent can be honest instead of guessing."""
    local = [r for r in c.restaurants.values() if r.city == user.city]
    notes = []
    if unsafe:
        notes.append(f"{unsafe} dishes matched but all break the user's diet or allergens "
                     f"({eater.diet}; {', '.join(sorted(eater.allergens)) or 'no allergens'}).")
    else:
        wanted = words | cuisine_words
        exists = any(_matches(wanted, d, r) for r in local for d in c.menus[r.id])
        if exists:
            notes.append("Dishes like this exist, but none fit the price, rating, spice or time limits.")
        else:
            notes.append(f"Nothing in {user.city} matches this request. Do not pretend otherwise.")
            close = get_close_matches(query, [r.name for r in local if r.is_open], n=3, cutoff=0.6)
            if close:
                notes.append(f"Similar restaurant names in {user.city}: {', '.join(close)}. Ask before using one.")
    safe = sorted({r.cuisine for r in local if r.is_open
                   and any(not food_violations(eater, d) for d in c.menus[r.id])})
    notes.append(f"Cuisines with safe dishes for this user in {user.city}: {', '.join(safe) or 'none'}. "
                 "Offer one as an alternative.")
    return notes
