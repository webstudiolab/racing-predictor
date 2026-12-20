from racepred.parse.weight import parse_weight_lbs


def test_weight():
    assert parse_weight_lbs("9-7") == 133
    assert parse_weight_lbs("10-0") == 140
    assert parse_weight_lbs("133") == 133
    assert parse_weight_lbs("x-y") is None
    assert parse_weight_lbs(None) is None
