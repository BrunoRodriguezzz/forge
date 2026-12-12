import pytest

from pages import parse_page_ranges


@pytest.mark.parametrize(
    ("spec", "expected"),
    [
        ("1-3,5", [1, 2, 3, 5]),
        ("5", [5]),
        ("3-3", [3]),
        ("5,1-3", [1, 2, 3, 5]),
        ("1-3,2-4", [1, 2, 3, 4]),
        ("2,2,2", [2]),
        (" 1 - 3 , 5 ", [1, 2, 3, 5]),
        ("1-10", list(range(1, 11))),
    ],
)
def test_valid_specs(spec, expected):
    assert parse_page_ranges(spec, max_page=10) == expected


@pytest.mark.parametrize(
    "spec",
    [
        "",
        "   ",
        "3-1",
        "0",
        "0-2",
        "11",
        "9-11",
        "abc",
        "1-",
        "-3",
        "1-2-3",
        "1,,2",
    ],
)
def test_invalid_specs_raise_value_error(spec):
    with pytest.raises(ValueError):
        parse_page_ranges(spec, max_page=10)
