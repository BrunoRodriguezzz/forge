from printer import select_pages


def test_select_pages_is_one_based():
    assert select_pages(["a", "b", "c"], [1, 3]) == ["a", "c"]
