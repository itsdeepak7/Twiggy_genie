from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..auth import EMAIL, RateLimit, current_user, hasher, issue_token, password_ok, raw_token, sha256
from ..config import settings
from ..db import get_db
from ..models import Token, User
from ..services.eta import LOCALITIES
from ..services.guardrails import KNOWN_ALLERGENS, normalize_allergens, normalize_diet

router = APIRouter(prefix="/api")
login_limit = RateLimit(10)
eval_limit = RateLimit(settings.eval_tokens_per_minute)
Allergen = Annotated[str, Field(max_length=40)]


class Profile(BaseModel):
    diet: str
    allergens: list[Allergen] = Field(default=[], max_length=30)
    city: str
    budget: int | None = Field(default=None, ge=0, le=1_000_000)

    @field_validator("diet")
    @classmethod
    def _diet(cls, v):
        return normalize_diet(v)

    @field_validator("allergens")
    @classmethod
    def _allergens(cls, v):
        return normalize_allergens(v)

    @field_validator("city")
    @classmethod
    def _city(cls, v):
        name = {"bangalore": "Bengaluru", "new delhi": "Delhi", "bombay": "Mumbai"}.get(
            v.strip().lower(), v.strip().title())
        if name not in LOCALITIES:
            raise ValueError(f"city must be one of {', '.join(LOCALITIES)}")
        return name


class FullProfile(Profile):
    name: str = Field(default="", max_length=80)
    locality: str = "City Centre"
    address_line: str = Field(default="", max_length=120)


class Signup(FullProfile):
    email: str = Field(max_length=254)
    password: str = Field(min_length=8, max_length=128)


class Login(BaseModel):
    email: str = Field(max_length=254)
    password: str = Field(max_length=128)


def apply_profile(user: User, p: Profile) -> None:
    user.diet, user.allergens, user.city, user.budget = p.diet, p.allergens, p.city, p.budget
    locality = getattr(p, "locality", "City Centre")
    if locality not in LOCALITIES[p.city]:
        raise HTTPException(422, f"locality must be one of {', '.join(LOCALITIES[p.city])}")
    user.lat, user.lng = LOCALITIES[p.city][locality]
    line = getattr(p, "address_line", "").strip()
    user.address = f"{line}, {locality}" if line else locality
    user.name = getattr(p, "name", "").strip()


def profile_out(user: User) -> dict:
    line, _, locality = user.address.rpartition(", ")
    return {"email": user.email, "name": user.name, "diet": user.diet, "allergens": user.allergens,
            "budget": user.budget, "city": user.city, "locality": locality, "address_line": line}


@router.get("/options")
def options():
    return {"cities": {c: list(places) for c, places in LOCALITIES.items()}, "allergens": sorted(KNOWN_ALLERGENS)}


@router.post("/signup", status_code=201, dependencies=[Depends(login_limit)])
def signup(body: Signup, db: Session = Depends(get_db)):
    email = body.email.strip().lower()
    if not EMAIL.fullmatch(email):
        raise HTTPException(422, "Enter a valid email address")
    user = User(email=email, password_hash=hasher.hash(body.password))
    apply_profile(user, body)
    db.add(user)
    try:
        db.flush()
    except IntegrityError:
        raise HTTPException(409, "That email already has an account") from None
    token = issue_token(db, user)
    db.commit()
    return {"token": token, "profile": profile_out(user)}


@router.post("/login", dependencies=[Depends(login_limit)])
def login(body: Login, db: Session = Depends(get_db)):
    user = db.scalars(select(User).where(User.email == body.email.strip().lower())).first()
    if not password_ok(user, body.password):
        raise HTTPException(401, "Wrong email or password")
    token = issue_token(db, user)
    db.commit()
    return {"token": token, "profile": profile_out(user)}


@router.post("/logout", status_code=204)
def logout(token: str = Depends(raw_token), db: Session = Depends(get_db)):
    db.execute(delete(Token).where(Token.token_hash == sha256(token)))
    db.commit()


@router.get("/me")
def me(user: User = Depends(current_user)):
    return profile_out(user)


@router.put("/me")
def update_me(body: FullProfile, user: User = Depends(current_user), db: Session = Depends(get_db)):
    apply_profile(user, body)
    db.commit()
    return profile_out(user)


@router.post("/eval/token", dependencies=[Depends(eval_limit)])
def eval_token(body: Profile, db: Session = Depends(get_db)):
    """Contract endpoint for the automated tests: a fresh user with this profile."""
    user = User()
    apply_profile(user, body)
    db.add(user)
    db.flush()
    token = issue_token(db, user)
    db.commit()
    return {"token": token}
