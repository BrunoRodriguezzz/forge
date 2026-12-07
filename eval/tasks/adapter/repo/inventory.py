from dataclasses import dataclass


@dataclass
class Item:
    sku: str
    quantity: int
    minimum: int


class Inventory:
    def __init__(self, items: list[Item]) -> None:
        self._items = {item.sku: item for item in items}

    def quantity(self, sku: str) -> int:
        return self._items[sku].quantity

    def remove(self, sku: str, qty: int) -> None:
        if qty <= 0:
            raise ValueError("qty must be positive")
        item = self._items[sku]
        if qty > item.quantity:
            raise ValueError(f"not enough stock for {sku}")
        item.quantity -= qty
