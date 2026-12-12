from dataclasses import dataclass

from notifications import StockAlerts, sms_alerts_from_env


@dataclass
class Item:
    sku: str
    quantity: int
    minimum: int


class Inventory:
    def __init__(self, items: list[Item], alerts: StockAlerts | None = None) -> None:
        self._items = {item.sku: item for item in items}
        self._alerts = alerts

    def quantity(self, sku: str) -> int:
        return self._items[sku].quantity

    def remove(self, sku: str, qty: int) -> None:
        if qty <= 0:
            raise ValueError("qty must be positive")
        item = self._items[sku]
        if qty > item.quantity:
            raise ValueError(f"not enough stock for {sku}")
        was_above_minimum = item.quantity >= item.minimum
        item.quantity -= qty
        if was_above_minimum and item.quantity < item.minimum:
            alerts = self._alerts if self._alerts is not None else sms_alerts_from_env()
            alerts.low_stock(sku, item.quantity)
