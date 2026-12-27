from fastapi import APIRouter, Depends, Header
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.orm import Session

from ..auth import RateLimit, current_user
from ..db import get_db
from ..models import User
from ..services import group
from ..services.guardrails import normalize_allergens, normalize_diet
from .accounts import Allergen
from .commerce import AddItem, SetQuantity

router = APIRouter(prefix="/api/group")
join_limit = RateLimit(20)


class Join(BaseModel):
    name: str = Field(min_length=1, max_length=40)
    diet: str
    allergens: list[Allergen] = Field(default=[], max_length=30)

    @field_validator("diet")
    @classmethod
    def _diet(cls, v):
        return normalize_diet(v)

    @field_validator("allergens")
    @classmethod
    def _allergens(cls, v):
        return normalize_allergens(v)


@router.post("")
def share(user: User = Depends(current_user), db: Session = Depends(get_db)):
    return {"code": group.share(db, user)}


@router.post("/{code}/join", dependencies=[Depends(join_limit)])
def join(code: str, body: Join, db: Session = Depends(get_db)):
    return {"secret": group.join(db, code, body.name, body.diet, body.allergens)}


@router.get("/{code}")
def state(code: str, x_member: str | None = Header(None), db: Session = Depends(get_db)):
    return group.state(db, code, x_member)


@router.post("/{code}/items")
def add(code: str, body: AddItem, x_member: str = Header(), db: Session = Depends(get_db)):
    group.add(db, code, x_member, body.dish_id, body.quantity)
    return group.state(db, code, x_member)


@router.put("/{code}/items/{dish_id}")
def set_quantity(code: str, dish_id: str, body: SetQuantity, x_member: str = Header(),
                 db: Session = Depends(get_db)):
    group.set_quantity(db, code, x_member, dish_id, body.quantity)
    return group.state(db, code, x_member)
