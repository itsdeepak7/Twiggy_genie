"""Load the dataset. Safe to run on every start: it only inserts when empty."""
import json

from sqlalchemy import func, insert, select

from .config import ROOT
from .db import Base, SessionLocal, engine
from .models import Dish, Restaurant


def seed() -> None:
    Base.metadata.create_all(engine)
    with SessionLocal() as db:
        if db.scalar(select(func.count()).select_from(Dish)):
            return
        for model, name in ((Restaurant, "restaurants"), (Dish, "dishes")):
            rows = json.loads((ROOT / "data" / f"{name}.json").read_text(encoding="utf-8"))
            db.execute(insert(model), rows)
        db.commit()


if __name__ == "__main__":
    seed()
    print("seeded")
