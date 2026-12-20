import pytest

from racepred.parse.lengths import cumulative_beaten, lb_per_length, parse_margin


@pytest.mark.parametrize(
    "text,val",
    [
        ("nse", 0.05),
        ("shd", 0.1),
        ("hd", 0.2),
        ("snk", 0.25),
        ("nk", 0.3),
        ("dht", 0.0),
        ("dist", 30.0),
        ("½", 0.5),
        ("¼", 0.25),
        ("¾", 0.75),
        ("1½", 1.5),
        ("2", 2.0),
        ("12¾", 12.75),
        ("45", 30.0),
    ],
)
def test_margin(text, val):
    assert parse_margin(text, cap=30.0) == pytest.approx(val)


def test_cumulative_and_cap():
    assert cumulative_beaten(["", "nk", "1½", "dist"], cap=30.0) == pytest.approx([0.0, 0.3, 1.8, 30.0])


def test_lb_per_length():
    assert lb_per_length("flat", 5) == 3.0
    assert lb_per_length("flat", 6) == 3.0
    assert lb_per_length("flat", 7) == 2.5
    assert lb_per_length("flat", 10) == 2.0
    assert lb_per_length("flat", 12) == 1.75
    assert lb_per_length("flat", 14) == 1.5
    assert lb_per_length("jumps", 20) == 1.5
    assert lb_per_length("jumps", 24) == 1.25
