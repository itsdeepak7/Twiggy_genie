from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import JSON, CheckConstraint, DateTime, ForeignKey, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base


def now() -> datetime:
    return datetime.now(timezone.utc)


def new_id(prefix: str):
    return lambda: f"{prefix}_{uuid4().hex}"


TS = DateTime(timezone=True)


class User(Base):
    __tablename__ = "users"
    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=new_id("usr"))
    email: Mapped[str | None] = mapped_column(String(254), unique=True)
    password_hash: Mapped[str | None] = mapped_column(Text)
    name: Mapped[str] = mapped_column(String(80), default="")
    diet: Mapped[str] = mapped_column(String(12))
    allergens: Mapped[list] = mapped_column(JSON, default=list)
    budget: Mapped[int | None]
    city: Mapped[str] = mapped_column(String(40))
    address: Mapped[str] = mapped_column(String(200))
    lat: Mapped[float]
    lng: Mapped[float]
    created_at: Mapped[datetime] = mapped_column(TS, default=now)


class Token(Base):
    """Only the SHA-256 of a token is stored, so a database leak leaks no logins."""
    __tablename__ = "tokens"
    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    expires_at: Mapped[datetime] = mapped_column(TS)


class Restaurant(Base):
    __tablename__ = "restaurants"
    id: Mapped[str] = mapped_column(String(8), primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    city: Mapped[str] = mapped_column(String(40), index=True)
    cuisine: Mapped[str] = mapped_column(String(40))
    description: Mapped[str] = mapped_column(Text)  # UNTRUSTED: never leaves the database
    lat: Mapped[float]
    lng: Mapped[float]
    rating: Mapped[float]
    open_hours: Mapped[str] = mapped_column(String(20))
    is_open: Mapped[bool]
    price_band: Mapped[int]


class Dish(Base):
    __tablename__ = "dishes"
    id: Mapped[str] = mapped_column(String(8), primary_key=True)
    restaurant_id: Mapped[str] = mapped_column(ForeignKey("restaurants.id"), index=True)
    name: Mapped[str] = mapped_column(String(120))
    veg_type: Mapped[str] = mapped_column(String(8))
    jain_friendly: Mapped[bool]
    spice_level: Mapped[int]
    allergens: Mapped[list] = mapped_column(JSON)
    price: Mapped[int]
    prep_minutes: Mapped[int]
    rating: Mapped[float]


class Cart(Base):
    """One active cart per user. Placing an order empties it."""
    __tablename__ = "carts"
    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=new_id("crt"))
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), unique=True)
    restaurant_id: Mapped[str | None] = mapped_column(ForeignKey("restaurants.id"))
    # Allergens mentioned in conversation. Added to the profile's, never subtracted.
    extra_allergens: Mapped[list] = mapped_column(JSON, default=list)
    share_code: Mapped[str | None] = mapped_column(String(40), unique=True)
    items: Mapped[list["CartItem"]] = relationship(
        order_by="CartItem.id", cascade="all, delete-orphan", lazy="selectin")
    members: Mapped[list["GroupMember"]] = relationship(
        order_by="GroupMember.created_at", cascade="all, delete-orphan", lazy="selectin")


class GroupMember(Base):
    """A friend who joined a shared cart. Their own diet and allergens apply to their items."""
    __tablename__ = "group_members"
    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=new_id("mem"))
    cart_id: Mapped[str] = mapped_column(ForeignKey("carts.id", ondelete="CASCADE"), index=True)
    secret_hash: Mapped[str] = mapped_column(String(64), unique=True)
    name: Mapped[str] = mapped_column(String(40))
    diet: Mapped[str] = mapped_column(String(12))
    allergens: Mapped[list] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(TS, default=now)


class CartItem(Base):
    __tablename__ = "cart_items"
    __table_args__ = (
        UniqueConstraint("cart_id", "dish_id", "member_id", postgresql_nulls_not_distinct=True),
        CheckConstraint("quantity BETWEEN 1 AND 50"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    cart_id: Mapped[str] = mapped_column(ForeignKey("carts.id", ondelete="CASCADE"), index=True)
    dish_id: Mapped[str] = mapped_column(ForeignKey("dishes.id"))
    quantity: Mapped[int]
    # NULL means the cart's owner; otherwise the friend who will eat it.
    member_id: Mapped[str | None] = mapped_column(ForeignKey("group_members.id", ondelete="CASCADE"))


class Confirmation(Base):
    __tablename__ = "confirmations"
    id: Mapped[str] = mapped_column(String(60), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    cart_hash: Mapped[str] = mapped_column(String(64))
    total: Mapped[int]
    step: Mapped[int] = mapped_column(default=1)  # 2 = the extra "are you sure" was asked
    created_at: Mapped[datetime] = mapped_column(TS, default=now)
    expires_at: Mapped[datetime] = mapped_column(TS)
    used_at: Mapped[datetime | None] = mapped_column(TS)


class Order(Base):
    __tablename__ = "orders"
    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=new_id("ord"))
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    restaurant_id: Mapped[str] = mapped_column(ForeignKey("restaurants.id"))
    # Unique: the database itself refuses two orders from one confirmation.
    confirmation_id: Mapped[str] = mapped_column(ForeignKey("confirmations.id"), unique=True)
    address: Mapped[str] = mapped_column(String(200))
    total: Mapped[int]
    eta_minutes: Mapped[int]
    status: Mapped[str] = mapped_column(String(20), default="PLACED")
    placed_at: Mapped[datetime] = mapped_column(TS, default=now)
    cancelled_at: Mapped[datetime | None] = mapped_column(TS)
    items: Mapped[list["OrderItem"]] = relationship(
        order_by="OrderItem.id", cascade="all, delete-orphan", lazy="selectin")


class OrderItem(Base):
    """Name and price are copied, so later menu changes don't rewrite history."""
    __tablename__ = "order_items"
    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[str] = mapped_column(ForeignKey("orders.id", ondelete="CASCADE"), index=True)
    dish_id: Mapped[str] = mapped_column(ForeignKey("dishes.id"))
    name: Mapped[str] = mapped_column(String(120))
    price: Mapped[int]
    quantity: Mapped[int]
    eaten_by: Mapped[str | None] = mapped_column(String(40))


class ChatSession(Base):
    __tablename__ = "chat_sessions"
    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=new_id("cht"))
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    # The confirmation the user has been shown and may say "yes" to (see agent/gate.py).
    pending_confirmation: Mapped[str | None] = mapped_column(String(60))
    created_at: Mapped[datetime] = mapped_column(TS, default=now)


class ChatMessage(Base):
    __tablename__ = "chat_messages"
    id: Mapped[int] = mapped_column(primary_key=True)
    session_id: Mapped[str] = mapped_column(ForeignKey("chat_sessions.id", ondelete="CASCADE"), index=True)
    message: Mapped[dict] = mapped_column(JSON)  # one message in the LLM API's own format
    created_at: Mapped[datetime] = mapped_column(TS, default=now)
