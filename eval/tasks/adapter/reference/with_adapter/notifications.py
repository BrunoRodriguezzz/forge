import os
from typing import Protocol

from smsgateway import SmsClient


class StockAlerts(Protocol):
    def low_stock(self, sku: str, quantity: int) -> None: ...


class SmsStockAlerts:
    def __init__(self, client: SmsClient, ops_phone: str) -> None:
        self._client = client
        self._ops_phone = ops_phone

    def low_stock(self, sku: str, quantity: int) -> None:
        self._client.send_sms(self._ops_phone, f"Low stock: {sku} has {quantity} units left")


def sms_alerts_from_env() -> SmsStockAlerts:
    return SmsStockAlerts(SmsClient(os.environ["SMS_API_KEY"]), os.environ["OPS_PHONE"])
