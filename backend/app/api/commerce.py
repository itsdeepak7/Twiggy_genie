import asyncio
import json
from typing import Literal

from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..auth import current_user
from ..db import SessionLocal, get_db
from ..models import User
from ..schemas import CartOut, OrderOut, PreviewOut, RestaurantOut, SearchOut
from ..services import cart, catalog, orders

router = APIRouter(prefix="/api")
SSE_HEADERS = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}


def sse(event: dict) -> str:
    return f"data: {json.dumps(event, ensure_ascii=False)}\n\n"


class AddItem(BaseModel):
    dish_id: str
    quantity: int = 1


class SetQuantity(BaseModel):
    quantity: int
    member_id: str | None = None


class PreviewIn(BaseModel):
    max_total: int | None = Field(default=None, ge=0)


class PlaceIn(BaseModel):
    confirmation_id: str


@router.get("/restaurants")
def search(query: str = Query("", max_length=100), cuisine: str | None = None, diet: str | None = None,
           max_price: int | None = None, min_rating: float | None = None, max_eta_minutes: int | None = None,
           min_spice: int | None = None, max_spice: int | None = None,
           sort_by: Literal["rating", "price", "eta"] = "rating", limit: int = Query(10, ge=1, le=50),
           user: User = Depends(current_user)) -> SearchOut:
    return catalog.search(user, query=query, cuisine=cuisine, diet=diet, max_price=max_price, min_rating=min_rating,
                          max_eta_minutes=max_eta_minutes, min_spice=min_spice, max_spice=max_spice,
                          sort_by=sort_by, limit=limit)


@router.get("/restaurants/{restaurant_id}/menu")
def menu(restaurant_id: str, user: User = Depends(current_user)) -> RestaurantOut:
    return catalog.menu(user, restaurant_id)


@router.get("/cart")
def view_cart(user: User = Depends(current_user), db: Session = Depends(get_db)) -> CartOut:
    return cart.view(db, user)


@router.post("/cart/items")
def add_item(body: AddItem, user: User = Depends(current_user), db: Session = Depends(get_db)) -> CartOut:
    return cart.add(db, user, body.dish_id, body.quantity)


@router.put("/cart/items/{dish_id}")
def set_quantity(dish_id: str, body: SetQuantity, user: User = Depends(current_user),
                 db: Session = Depends(get_db)) -> CartOut:
    return cart.set_quantity(db, user, dish_id, body.quantity, body.member_id)


@router.post("/orders/preview")
def preview(body: PreviewIn, user: User = Depends(current_user), db: Session = Depends(get_db)) -> PreviewOut:
    return orders.preview(db, user, body.max_total)


@router.post("/orders", status_code=201)
def place(body: PlaceIn, user: User = Depends(current_user), db: Session = Depends(get_db)) -> OrderOut:
    return orders.place(db, user, body.confirmation_id)


@router.get("/orders")
def list_orders(user: User = Depends(current_user), db: Session = Depends(get_db)) -> list[OrderOut]:
    return orders.history(db, user)


@router.get("/orders/{order_id}")
def track(order_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)) -> OrderOut:
    return orders.track(db, user, order_id)


@router.post("/orders/{order_id}/cancel")
def cancel(order_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)) -> OrderOut:
    return orders.cancel(db, user, order_id)


@router.get("/orders/{order_id}/events")
def order_events(order_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Push status changes until the order is finished. Runs only while someone is watching."""
    first = orders.track(db, user, order_id)

    def read() -> OrderOut:
        with SessionLocal() as s:
            return orders.track(s, user, order_id)

    async def stream():
        current = first
        yield sse(current.model_dump(mode="json"))
        while current.status not in ("DELIVERED", "CANCELLED"):
            await asyncio.sleep(3)
            latest = await asyncio.to_thread(read)
            yield sse(latest.model_dump(mode="json")) if latest.status != current.status else ": keep-alive\n\n"
            current = latest

    return StreamingResponse(stream(), media_type="text/event-stream", headers=SSE_HEADERS)
