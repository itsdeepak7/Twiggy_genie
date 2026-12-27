"""Group orders: friends add to a shared cart. Each dish is checked against whoever will eat it."""
import re
import secrets

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..auth import sha256
from ..errors import TwiggyError
from ..models import Cart, GroupMember, User
from . import cart as carts
from . import catalog
from .guardrails import Eater

MAX_MEMBERS = 15


def share(db: Session, user: User) -> str:
    cart = carts.locked_cart(db, user)
    cart.share_code = cart.share_code or secrets.token_urlsafe(12)
    db.commit()
    return cart.share_code


def _open_cart(db: Session, code: str) -> tuple[Cart, User]:
    cart = db.scalars(select(Cart).where(Cart.share_code == code)).first()
    if not cart:
        raise TwiggyError("GROUP_NOT_FOUND", "This group order has ended or the link is wrong.", "Ask the host.")
    return cart, db.get(User, cart.user_id)


def join(db: Session, code: str, name: str, diet: str, allergens: list[str]) -> str:
    _, host = _open_cart(db, code)
    cart = carts.locked_cart(db, host)
    if len(cart.members) >= MAX_MEMBERS:
        raise TwiggyError("GROUP_FULL", f"A group can have at most {MAX_MEMBERS} friends.")
    # The name is read by the host's agent, so keep it to something that can only be a name.
    clean = " ".join(re.sub(r"[^\w\s]|[\d_]", "", name).split()[:2])[:20]
    taken = {m.name.lower() for m in cart.members} | {"you"}
    if not clean or clean.lower() in taken:
        raise TwiggyError("BAD_NAME", "Pick a different name, letters only.")
    secret = secrets.token_urlsafe(24)
    cart.members.append(GroupMember(secret_hash=sha256(secret), name=clean, diet=diet, allergens=allergens))
    db.commit()
    return secret


def member_context(db: Session, code: str, secret: str) -> tuple[Cart, User, GroupMember]:
    cart, host = _open_cart(db, code)
    member = next((m for m in cart.members if m.secret_hash == sha256(secret)), None)
    if not member:
        raise TwiggyError("NOT_A_MEMBER", "Join this group order first.")
    return cart, host, member


def state(db: Session, code: str, secret: str | None) -> dict:
    """What a friend may see. The host's address, budget and allergens are left out."""
    cart, host = _open_cart(db, code)
    out = carts.cart_out(cart, host)
    view = {"host": host.name or "Your friend", "restaurant_name": out.restaurant_name, "total": out.total,
            "items": [i.model_dump(include={"dish_id", "name", "price", "quantity", "for_person"})
                      | {"mine": False} for i in out.items],
            "member": None, "menu": []}
    if secret:
        _, _, member = member_context(db, code, secret)
        view["member"] = {"name": member.name, "diet": member.diet, "allergens": member.allergens}
        for shown, line in zip(view["items"], out.items):
            shown["mine"] = line.member_id == member.id
            if shown["for_person"] == "you":
                shown["for_person"] = view["host"]
        if cart.restaurant_id:
            c = catalog.catalog()
            r, eater = c.restaurants[cart.restaurant_id], Eater(member.diet, frozenset(member.allergens))
            view["menu"] = [catalog.dish_out(d, r, host, eater).model_dump() for d in c.menus[r.id]]
    return view


def add(db: Session, code: str, secret: str, dish_id: str, quantity: int) -> None:
    cart, host, member = member_context(db, code, secret)
    if not cart.items:
        raise TwiggyError("NO_RESTAURANT", "The host needs to pick a restaurant first.")
    carts.add(db, host, dish_id, quantity, member=member)


def set_quantity(db: Session, code: str, secret: str, dish_id: str, quantity: int) -> None:
    _, host, member = member_context(db, code, secret)
    carts.set_quantity(db, host, dish_id, quantity, member_id=member.id)
