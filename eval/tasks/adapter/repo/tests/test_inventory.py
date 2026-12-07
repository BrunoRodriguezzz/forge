import pytest

from inventory import Inventory, Item


def test_remove_decreases_quantity():
    inventory = Inventory([Item("A-1", 10, 2)])
    inventory.remove("A-1", 3)
    assert inventory.quantity("A-1") == 7


def test_remove_more_than_available_fails():
    inventory = Inventory([Item("A-1", 1, 0)])
    with pytest.raises(ValueError):
        inventory.remove("A-1", 2)


def test_remove_unknown_sku_fails():
    with pytest.raises(KeyError):
        Inventory([]).remove("nope", 1)
