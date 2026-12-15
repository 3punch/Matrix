"""Small university shop catalog and purchase records."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ShopItem:
    id: str
    title: str
    location: str
    price: int
    effects: tuple[tuple[str, int], ...]
    description: str

    def to_dict(self, price: int | None = None) -> dict:
        return {"id": self.id, "title": self.title, "location": self.location,
                "price": self.price if price is None else price, "effects": dict(self.effects),
                "description": self.description}


SHOP_ITEMS = {
    "food": ShopItem("food", "غذا", "cafeteria", 15, (("hunger", -25),), "وعدهٔ غذایی در کافه‌تریا"),
    "coffee": ShopItem("coffee", "قهوه", "cafeteria", 8, (("energy", 10), ("focus", 3)), "نوشیدنی برای انرژی و تمرکز"),
    "snack": ShopItem("snack", "میان‌وعده", "cafeteria", 6, (("hunger", -10),), "میان‌وعدهٔ سبک"),
    "book": ShopItem("book", "کتاب", "library", 25, (("focus", 15),), "کتاب مطالعه برای افزایش تمرکز"),
}
DEFAULT_PRICES = {item.id: item.price for item in SHOP_ITEMS.values()}
ITEM_ALIASES = {"غذا": "food", "قهوه": "coffee", "میان‌وعده": "snack", "میان وعده": "snack", "کتاب": "book"}


def normalize_item(value: str | None) -> str | None:
    if not isinstance(value, str):
        return None
    value = value.strip().casefold().replace("\u200c", " ")
    value = ITEM_ALIASES.get(value, value)
    return value if value in SHOP_ITEMS else None


def shop_catalog(prices: dict[str, int] | None = None) -> list[dict]:
    prices = prices or DEFAULT_PRICES
    return [item.to_dict(prices.get(item.id, item.price)) for item in SHOP_ITEMS.values()]


@dataclass(frozen=True)
class Transaction:
    id: int
    agent_id: str
    item: str
    quantity: int
    unit_price: int
    total: int
    balance_after: int
    tick: int
    day: int
    time: str
    location: str
    session_id: str = "default"
    created_at: str = ""

    def to_dict(self) -> dict:
        return {"id": self.id, "agent": self.agent_id, "item": self.item,
                "title": SHOP_ITEMS[self.item].title, "quantity": self.quantity,
                "unit_price": self.unit_price, "total": self.total, "balance_after": self.balance_after,
                "tick": self.tick, "day": self.day, "time": self.time, "location": self.location,
                "session": self.session_id}
