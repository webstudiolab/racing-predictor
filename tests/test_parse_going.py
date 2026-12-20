import pytest

from racepred.parse.going import going_group, going_index


@pytest.mark.parametrize(
    "text,idx",
    [
        ("Hard", 1),
        ("Firm", 2),
        ("Good To Firm", 3),
        ("Good", 4),
        ("Good To Yielding", 4.5),
        ("Good To Soft", 5),
        ("Yielding", 5),
        ("Yielding To Soft", 5.5),
        ("Soft", 6),
        ("Soft To Heavy", 7),
        ("Heavy", 8),
        ("  good  to   SOFT ", 5),
        ("Good (Good To Soft in places)", 4),
        ("Soft (Heavy in places)", 6),
    ],
)
def test_turf(text, idx):
    assert going_index(text, "Turf") == idx


@pytest.mark.parametrize(
    "text,idx", [("Fast", 1), ("Standard To Fast", 2), ("Standard", 3), ("Standard To Slow", 4), ("Slow", 5)]
)
def test_aw(text, idx):
    assert going_index(text, "AW") == idx


def test_unknown_and_groups():
    assert going_index("Muddy", "Turf") is None
    assert going_group(3.0, "AW") == "aw"
    assert going_group(4.5, "Turf") == "firm_good"
    assert going_group(5.0, "Turf") == "soft_heavy"
    assert going_group(None, "Turf") is None
