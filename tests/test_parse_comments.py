import pytest

from racepred.parse.comments import style_score


@pytest.mark.parametrize(
    "text,score",
    [
        ("made all - kept on well", 1),
        ("Led until 1f out", 1),
        ("soon led", 1),
        ("set pace", 1),
        ("prominent - weakened", 2),
        ("tracked leaders", 2),
        ("chased leader", 2),
        ("pressed leader", 2),
        ("with leader", 2),
        ("midfield", 3),
        ("mid-division - no impression", 3),
        ("in touch", 3),
        ("tracked - one pace", 3),
        ("held up - stayed on", 4),
        ("towards rear", 4),
        ("in rear", 4),
        ("always behind", 4),
        ("slowly away", 5),
        ("dwelt", 5),
        ("missed break", 5),
        ("last early - kept on", 5),
        ("pulled hard - weakened", None),
        ("", None),
        (None, None),
        ("ran on", None),
    ],
)
def test_style(text, score):
    assert style_score(text) == score
