"""Shapes returned by both the REST API and the MCP tools."""
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

OrderStatus = Literal["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED", "CANCELLED"]


class DishOut(BaseModel):
    dish_id: str
    name: str
    price: int = Field(description="Rupees")
    veg_type: str
    jain_friendly: bool
    spice_level: int = Field(description="0 (none) to 5 (hottest)")
    allergens: list[str]
    rating: float
    prep_minutes: int
    eta_minutes: int = Field(description="Prep plus travel to the user's address")
    can_order: bool
    blocked_reasons: list[str] = []


class RestaurantOut(BaseModel):
    restaurant_id: str
    name: str
    city: str
    cuisine: str
    description: str
    rating: float
    price_band: int
    is_open: bool
    open_hours: str
    distance_km: float
    dishes: list[DishOut]


class SearchOut(BaseModel):
    restaurants: list[RestaurantOut]
    total_matching_dishes: int
    hidden_unsafe_dishes: int = Field(description="Matched the request but break the user's diet or allergens")
    notes: list[str] = Field(description="Explain these to the user, especially when nothing was found")


class CartLine(BaseModel):
    dish_id: str
    name: str
    price: int
    quantity: int
    line_total: int
    veg_type: str
    spice_level: int
    allergens: list[str]
    for_person: str = Field(description="'you', or a friend's name in a group order")
    member_id: str | None = None
    problems: list[str] = []


class CartOut(BaseModel):
    restaurant_id: str | None
    restaurant_name: str | None
    items: list[CartLine]
    total: int = Field(description="Rupees. There are no extra fees")
    eta_minutes: int | None
    budget: int | None
    over_budget: bool
    notes: list[str] = []


class PreviewOut(BaseModel):
    confirmation_id: str
    expires_at: datetime
    cart: CartOut
    delivery_address: str
    needs_second_confirmation: bool
    warnings: list[str]
    next_step: str


class OrderItemOut(BaseModel):
    dish_id: str
    name: str
    price: int
    quantity: int
    eaten_by: str | None


class OrderOut(BaseModel):
    order_id: str
    status: OrderStatus
    restaurant_id: str
    restaurant_name: str
    items: list[OrderItemOut]
    total: int
    delivery_address: str
    eta_minutes: int
    placed_at: datetime
    can_cancel: bool
