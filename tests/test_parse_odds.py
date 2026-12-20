import pytest

from racepred.parse.odds import parse_odds


@pytest.mark.parametrize(
    "text,dec,fav",
    [
        ("11/4", 3.75, False),
        ("1/2", 1.5, False),
        ("evs", 2.0, False),
        ("evens", 2.0, False),
        ("EVS", 2.0, False),
        ("Evens", 2.0, False),
        ("11/4F", 3.75, True),
        ("5/2J", 3.5, True),
        ("7/4JF", 2.75, True),
        ("9/2CF", 5.5, True),
        ("EvsF", 2.0, True),
        ("3.75", 3.75, False),
        ("12.5", 12.5, False),
        ("", None, False),
        ("No Odds", None, False),
        (None, None, False),
        ("abc", None, False),
    ],
)
def test_odds(text, dec, fav):
    d, f = parse_odds(text)
    assert d == dec
    assert f is fav
