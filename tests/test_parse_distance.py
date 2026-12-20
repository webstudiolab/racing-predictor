import pytest

from racepred.parse.distance import distance_yards, parse_distance_yards


@pytest.mark.parametrize(
    "text,yards",
    [
        ("1m2f110y", 2310),
        ("2m½f", 3630),
        ("5f", 1100),
        ("1m", 1760),
        ("7½f", 1650),
        ("2m4f", 4400),
        ("", None),
        ("xyz", None),
    ],
)
def test_distance(text, yards):
    assert parse_distance_yards(text) == yards


def test_numeric_columns_win():
    assert distance_yards("5f", dist_y="1120") == 1120
    assert distance_yards("5f", dist_f="6.0f") == 1320
    assert distance_yards("5f") == 1100
