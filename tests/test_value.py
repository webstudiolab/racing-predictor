import numpy as np
import pandas as pd
import pytest

from racepred.predict.value import add_value_columns, full_kelly, kelly_fraction, kelly_stake


def test_spec_kelly_example():
    assert full_kelly(0.25, 5.0) == pytest.approx(0.0625)
    assert kelly_fraction(0.25, 5.0) == pytest.approx(0.015625)
    assert kelly_stake(0.25, 5.0) == pytest.approx(15.63, abs=0.005)


def test_kelly_floor_and_cap():
    assert kelly_fraction(0.1, 5.0) == 0.0
    assert kelly_fraction(0.9, 5.0) == pytest.approx(0.02)


def test_flags_meet_every_rule():
    df = pd.DataFrame(
        {
            "p_final": [0.3, 0.3, 0.01, 0.3, 0.3, 0.3, 0.3],
            "price": [4.0, 1.4, 200.0, 4.0, 4.0, 50.0, 3.4],
            "r_field_size": [8, 8, 8, 2, 8, 8, 8],
            "region": ["GB", "GB", "GB", "GB", "IRE", "GB", "GB"],
        }
    )
    out = add_value_columns(df)
    assert out["value_flag"].tolist() == [True, False, False, False, False, False, False]
    assert np.allclose(out["fair_odds"], 1 / out["p_final"])
    assert out.loc[0, "stake_level"] == 1.0 and out.loc[1, "stake_kelly"] == 0.0
