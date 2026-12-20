from __future__ import annotations

import datetime as dt
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from racepred.config import ROOT
from racepred.pipeline.jobs import run_predict_date
from racepred.sources.fake import FakeScraper
from tests.conftest import N_DAYS, START

PAGES = ["app/Home.py", *sorted(str(p.relative_to(ROOT)) for p in Path(ROOT, "app", "pages").glob("*.py"))]


@pytest.fixture(scope="module")
def data_dir(trained, monkeypatch_module):
    s, _ = trained
    day = START + dt.timedelta(days=N_DAYS - 3)
    run_predict_date(s, day, scraper=FakeScraper())
    monkeypatch_module.setenv("RACEPRED_DATA_DIR", str(s.root))
    return s, day


@pytest.fixture(scope="module")
def monkeypatch_module():
    mp = pytest.MonkeyPatch()
    yield mp
    mp.undo()


@pytest.mark.parametrize("page", PAGES)
def test_page_loads_without_errors(page, data_dir):
    s, day = data_dir
    at = AppTest.from_file(str(ROOT / page), default_timeout=120)
    at.run()
    assert not at.exception, [e.message for e in at.exception]
    # Pages with a date picker: switch to the predicted date and rerun
    if at.date_input:
        at.date_input[0].set_value(day).run()
        assert not at.exception, [e.message for e in at.exception]
    if page.endswith("Home.py"):
        assert len(at.expander) > 0
        assert len(at.dataframe) > 0
    if page.endswith("3_Horses_jockeys_trainers.py"):
        at.text_input[0].input("horse 5").run()
        assert not at.exception, [e.message for e in at.exception]
