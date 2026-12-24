"""Creates the tables and loads the dataset. Safe to run more than once."""
import json
from pathlib import Path

from sqlalchemy import func, select

from backend.db import Base, Dish, Restaurant, Session, engine

DATA = Path(__file__).resolve().parent.parent / "data"


def read(name: str) -> list[dict]:
    return json.loads((DATA / name).read_text(encoding="utf-8"))


def seed() -> None:
    Base.metadata.create_all(engine)
    with Session() as db:
        if db.scalar(select(func.count()).select_from(Dish)) == 0:
            # Restaurants go first because every dish points to one.
            db.bulk_insert_mappings(Restaurant, read("restaurants.json"))
            db.flush()
            db.bulk_insert_mappings(Dish, read("dishes.json"))
            db.commit()
        print("restaurants:", db.scalar(select(func.count()).select_from(Restaurant)))
        print("dishes:", db.scalar(select(func.count()).select_from(Dish)))


if __name__ == "__main__":
    seed()
