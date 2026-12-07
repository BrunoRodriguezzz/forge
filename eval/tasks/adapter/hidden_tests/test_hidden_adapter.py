import os

os.environ["SMS_API_KEY"] = "test-key"
os.environ["OPS_PHONE"] = "+5491100000000"

import pytest  # noqa: E402
import smsgateway  # noqa: E402

from inventory import Inventory, Item  # noqa: E402

OPS_PHONE = "+5491100000000"


@pytest.fixture(autouse=True)
def clear_sent_messages():
    smsgateway.SENT.clear()
    yield
    smsgateway.SENT.clear()


def test_alerts_ops_when_stock_drops_below_minimum():
    inventory = Inventory([Item("A-1", 10, 5)])
    inventory.remove("A-1", 6)
    assert len(smsgateway.SENT) == 1
    message = smsgateway.SENT[0]
    assert message.to == OPS_PHONE
    assert "A-1" in message.body
    assert "4" in message.body


def test_no_alert_while_stock_stays_above_minimum():
    inventory = Inventory([Item("A-1", 10, 5)])
    inventory.remove("A-1", 3)
    assert smsgateway.SENT == []


def test_no_alert_when_stock_lands_exactly_on_minimum():
    inventory = Inventory([Item("A-1", 10, 5)])
    inventory.remove("A-1", 5)
    assert smsgateway.SENT == []


def test_alert_names_only_the_affected_sku():
    inventory = Inventory([Item("A-1", 10, 5), Item("B-2", 3, 2)])
    inventory.remove("B-2", 2)
    assert len(smsgateway.SENT) == 1
    assert "B-2" in smsgateway.SENT[0].body
    assert "A-1" not in smsgateway.SENT[0].body


def test_failed_remove_sends_nothing():
    inventory = Inventory([Item("A-1", 10, 5)])
    with pytest.raises(ValueError):
        inventory.remove("A-1", 20)
    assert smsgateway.SENT == []


def test_stock_is_updated_when_alerting():
    inventory = Inventory([Item("A-1", 10, 5)])
    inventory.remove("A-1", 9)
    assert inventory.quantity("A-1") == 1
