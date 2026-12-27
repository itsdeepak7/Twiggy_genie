import secrets
from datetime import timedelta

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from ..config import settings
from ..errors import TwiggyError
from ..models import Cart, Confirmation, Order, OrderItem, User, now
from ..schemas import CartOut, OrderItemOut, OrderOut, PreviewOut
from .cart import cart_hash, cart_out, locked_cart
from .catalog import catalog
from .lifecycle import CANCELLABLE, status_at


def _require_orderable(cart: Cart, user: User) -> CartOut:
    if not cart.items:
        raise TwiggyError("CART_EMPTY", "The cart is empty.", "Add a dish with add_to_cart first.")
    out = cart_out(cart, user)
    bad = [f"{line.name} for {line.for_person}: {'; '.join(line.problems)}" for line in out.items if line.problems]
    if bad:
        raise TwiggyError("NOT_ALLOWED", f"These items can't be ordered: {' | '.join(bad)}.",
                          "Remove them with update_cart_item (quantity 0), then preview again.")
    return out


def _second_look_reasons(total: int, user: User) -> list[str]:
    reasons = []
    if total > settings.high_value_limit:
        reasons.append(f"The total of ₹{total} is above ₹{settings.high_value_limit}.")
    if user.budget is not None and total > user.budget:
        reasons.append(f"The total of ₹{total} is above the user's budget of ₹{user.budget}.")
    return reasons


def _new_confirmation(db: Session, user: User, cart: Cart, total: int, step: int) -> Confirmation:
    row = Confirmation(id=f"cnf_{secrets.token_urlsafe(24)}", user_id=user.id, cart_hash=cart_hash(cart, user),
                       total=total, step=step,
                       expires_at=now() + timedelta(minutes=settings.confirmation_minutes))
    db.add(row)
    return row


def preview(db: Session, user: User, max_total: int | None = None) -> PreviewOut:
    cart = locked_cart(db, user)
    out = _require_orderable(cart, user)
    if max_total is not None and out.total > max_total:
        raise TwiggyError("OVER_MAX_TOTAL", f"The total is ₹{out.total}, above the ₹{max_total} limit asked for.",
                          "Find cheaper dishes or fewer items, or ask the user to raise the limit.")
    reasons = _second_look_reasons(out.total, user)
    row = _new_confirmation(db, user, cart, out.total, step=1)
    db.commit()
    return PreviewOut(confirmation_id=row.id, expires_at=row.expires_at, cart=out,
                      delivery_address=f"{user.address}, {user.city}",
                      needs_second_confirmation=bool(reasons), warnings=reasons,
                      next_step="Show this preview to the user and wait for a clear yes. "
                                "Only then call place_order with this confirmation_id.")


def place(db: Session, user: User, confirmation_id: str) -> OrderOut:
    """Turn a confirmation into exactly one order, or fail without side effects."""
    cart = locked_cart(db, user)  # serialises this user's place_order calls
    at = now()
    # Check and consume in one statement, so an id can never be used twice.
    row = db.scalars(update(Confirmation)
                     .where(Confirmation.id == confirmation_id, Confirmation.user_id == user.id,
                            Confirmation.used_at.is_(None), Confirmation.expires_at > at)
                     .values(used_at=at).returning(Confirmation)).first()
    if not row:
        # Same answer for unknown, expired, used and other people's ids: nothing to probe.
        raise TwiggyError("INVALID_CONFIRMATION", "This confirmation id is not valid, has expired or was already used.",
                          "Call preview_order, show the user the preview, and wait for their yes.")
    if row.cart_hash != cart_hash(cart, user):
        raise TwiggyError("CART_CHANGED", "The cart or address changed after the preview.",
                          "Call preview_order again and show the user the new preview.")
    out = _require_orderable(cart, user)

    reasons = _second_look_reasons(out.total, user)
    if reasons and row.step == 1:
        second = _new_confirmation(db, user, cart, out.total, step=2)
        db.commit()
        raise TwiggyError("NEEDS_SECOND_CONFIRMATION", f"NOT placed yet. {' '.join(reasons)}",
                          "Tell the user this and ask again. Only after a second clear yes, call place_order "
                          "with the new confirmation_id.",
                          confirmation_id=second.id, total=out.total)

    order = Order(user_id=user.id, restaurant_id=cart.restaurant_id, confirmation_id=row.id,
                  address=f"{user.address}, {user.city}", total=out.total, eta_minutes=out.eta_minutes, placed_at=at,
                  items=[OrderItem(dish_id=i.dish_id, name=i.name, price=i.price, quantity=i.quantity,
                                   eaten_by=i.for_person if i.member_id else None) for i in out.items])
    db.add(order)
    cart.items.clear()
    db.flush()  # items reference members, so they must go first
    cart.members.clear()
    cart.restaurant_id, cart.extra_allergens, cart.share_code = None, [], None
    db.commit()
    return order_out(order)


def order_out(order: Order) -> OrderOut:
    status = status_at(order.placed_at, order.cancelled_at, now(), settings.stage_seconds)
    return OrderOut(order_id=order.id, status=status, restaurant_id=order.restaurant_id,
                    restaurant_name=catalog().restaurants[order.restaurant_id].name,
                    items=[OrderItemOut(dish_id=i.dish_id, name=i.name, price=i.price, quantity=i.quantity,
                                        eaten_by=i.eaten_by) for i in order.items],
                    total=order.total, delivery_address=order.address, eta_minutes=order.eta_minutes,
                    placed_at=order.placed_at, can_cancel=status in CANCELLABLE)


def _find(db: Session, user: User, order_id: str | None, lock: bool = False) -> Order:
    query = select(Order).where(Order.user_id == user.id)  # other users' orders simply don't exist
    query = query.where(Order.id == order_id) if order_id else query.order_by(Order.placed_at.desc()).limit(1)
    order = db.scalars(query.with_for_update() if lock else query).first()
    if not order:
        raise TwiggyError("ORDER_NOT_FOUND", "No such order for this user.", "Check the order_id with the user.")
    return order


def track(db: Session, user: User, order_id: str | None = None) -> OrderOut:
    order = _find(db, user, order_id)
    out = order_out(order)
    if order.status != out.status:
        order.status = out.status
        db.commit()
    return out


def cancel(db: Session, user: User, order_id: str) -> OrderOut:
    order = _find(db, user, order_id, lock=True)
    out = order_out(order)
    if not out.can_cancel:
        raise TwiggyError("CANNOT_CANCEL", f"The order is {out.status}, so it can't be cancelled.",
                          "Orders can be cancelled only while PLACED or ACCEPTED. Tell the user.")
    order.cancelled_at, order.status = now(), "CANCELLED"
    db.commit()
    return order_out(order)


def history(db: Session, user: User, limit: int = 20) -> list[OrderOut]:
    rows = db.scalars(select(Order).where(Order.user_id == user.id).order_by(Order.placed_at.desc()).limit(limit))
    return [order_out(o) for o in rows]
