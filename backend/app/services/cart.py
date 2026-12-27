import hashlib
import json

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from ..errors import TwiggyError
from ..models import Cart, CartItem, GroupMember, User, new_id
from ..schemas import CartLine, CartOut
from .catalog import catalog, eater_for
from .eta import distance_km, eta_minutes
from .guardrails import Eater, check_dish, normalize_allergens, unverifiable

MAX_QUANTITY = 50


def locked_cart(db: Session, user: User) -> Cart:
    """The user's cart, created if missing and row-locked so parallel requests queue up."""
    db.execute(insert(Cart).values(id=new_id("crt")(), user_id=user.id, extra_allergens=[])
               .on_conflict_do_nothing(index_elements=["user_id"]))
    return db.scalars(select(Cart).where(Cart.user_id == user.id).with_for_update()
                      .execution_options(populate_existing=True)).one()


def eater_of(cart: Cart, user: User, member_id: str | None) -> Eater:
    if member_id is None:
        return eater_for(user, cart.extra_allergens)
    member = next(m for m in cart.members if m.id == member_id)
    return Eater(member.diet, frozenset(member.allergens))


def _require_allowed(problems: list[str], dish_name: str) -> None:
    if problems:
        raise TwiggyError("NOT_ALLOWED", f"{dish_name} can't be added: {'; '.join(problems)}.",
                          "Do not retry this dish. Tell the user why and offer a safe alternative.",
                          reasons=problems)


def _check_quantity(quantity: int, minimum: int) -> None:
    if not minimum <= quantity <= MAX_QUANTITY:
        raise TwiggyError("BAD_QUANTITY", f"Quantity must be between {minimum} and {MAX_QUANTITY}.",
                          "Ask the user for a quantity in that range.")


def add(db: Session, user: User, dish_id: str, quantity: int = 1, exclude_allergens=(),
        member: GroupMember | None = None) -> CartOut:
    _check_quantity(quantity, 1)
    c = catalog()
    dish = c.dish(dish_id)
    restaurant = c.restaurants[dish.restaurant_id]
    cart = locked_cart(db, user)
    if member is None and exclude_allergens:
        cart.extra_allergens = sorted(set(cart.extra_allergens) | set(normalize_allergens(exclude_allergens)))
    member_id = member.id if member else None
    _require_allowed(check_dish(eater_of(cart, user, member_id), user.city, dish, restaurant), dish.name)
    if cart.items and cart.restaurant_id != restaurant.id:
        raise TwiggyError("DIFFERENT_RESTAURANT",
                          f"The cart has items from {c.restaurants[cart.restaurant_id].name}. "
                          "One order can only come from one restaurant.",
                          "Ask the user; to switch, set the current items to quantity 0 with update_cart_item.")
    line = next((i for i in cart.items if i.dish_id == dish.id and i.member_id == member_id), None)
    if line:
        _check_quantity(line.quantity + quantity, 1)
        line.quantity += quantity
    else:
        cart.items.append(CartItem(dish_id=dish.id, quantity=quantity, member_id=member_id))
    cart.restaurant_id = restaurant.id
    db.commit()
    return cart_out(cart, user)


def set_quantity(db: Session, user: User, dish_id: str, quantity: int, member_id: str | None = None) -> CartOut:
    _check_quantity(quantity, 0)
    c = catalog()
    dish = c.dish(dish_id)
    cart = locked_cart(db, user)
    line = next((i for i in cart.items if i.dish_id == dish.id and i.member_id == member_id), None)
    if not line:
        raise TwiggyError("NOT_IN_CART", f"{dish.name} ({dish.id}) is not in the cart.",
                          "Use view_cart to see what is in it, or add_to_cart to add a dish.")
    if quantity == 0:
        cart.items.remove(line)
        if not cart.items:
            cart.restaurant_id = None
    else:
        _require_allowed(check_dish(eater_of(cart, user, member_id), user.city, dish,
                                    c.restaurants[dish.restaurant_id]), dish.name)
        line.quantity = quantity
    db.commit()
    return cart_out(cart, user)


def view(db: Session, user: User) -> CartOut:
    cart = db.scalars(select(Cart).where(Cart.user_id == user.id)).first()
    return cart_out(cart or Cart(user_id=user.id, items=[], members=[], extra_allergens=[]), user)


def cart_out(cart: Cart, user: User) -> CartOut:
    c = catalog()
    names = {m.id: m.name for m in cart.members}
    restaurant = c.restaurants[cart.restaurant_id] if cart.restaurant_id else None
    lines = []
    for item in cart.items:
        d = c.dishes[item.dish_id]
        lines.append(CartLine(
            dish_id=d.id, name=d.name, price=d.price, quantity=item.quantity, line_total=d.price * item.quantity,
            veg_type=d.veg_type, spice_level=d.spice_level, allergens=d.allergens,
            for_person=names.get(item.member_id, "you"), member_id=item.member_id,
            # Re-checked on every read: the profile may have changed since the dish was added.
            problems=check_dish(eater_of(cart, user, item.member_id), user.city, d, restaurant)))
    total = sum(line.line_total for line in lines)
    eta = None
    if lines:
        km = distance_km(user.lat, user.lng, restaurant.lat, restaurant.lng)
        eta = eta_minutes(max(c.dishes[i.dish_id].prep_minutes for i in cart.items), km)
    notes = []
    unknown = unverifiable(set(user.allergens) | set(cart.extra_allergens))
    if unknown:
        notes.append(f"Menu data has no label for: {', '.join(unknown)}. Safety can't be verified; tell the user.")
    return CartOut(restaurant_id=restaurant.id if restaurant else None,
                   restaurant_name=restaurant.name if restaurant else None, items=lines, total=total,
                   eta_minutes=eta, budget=user.budget,
                   over_budget=user.budget is not None and total > user.budget, notes=notes)


def cart_hash(cart: Cart, user: User) -> str:
    """Fingerprint of everything the user agreed to. Any change makes a confirmation stale."""
    c = catalog()
    items = sorted([i.dish_id, i.quantity, i.member_id or "", c.dishes[i.dish_id].price] for i in cart.items)
    payload = [items, cart.restaurant_id, user.address, user.city, sorted(cart.extra_allergens)]
    return hashlib.sha256(json.dumps(payload).encode()).hexdigest()
