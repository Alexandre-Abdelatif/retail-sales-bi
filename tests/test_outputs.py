"""Dashboard and Power BI files, on the invented shop."""

import re
from pathlib import Path

import pandas as pd
import pytest

from retail_bi import forecast, powerbi, repurchase
from retail_bi.config import Settings
from retail_bi.pipeline import store_results, weekly_revenue
from retail_bi.warehouse import build, kpi

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def finished(shop_raw, tmp_path_factory):
    """Warehouse with its results, closed, as `python -m retail_bi run` leaves it."""
    root = tmp_path_factory.mktemp("project")
    settings = Settings(root=root)
    con = build(shop_raw, settings, str(settings.warehouse_path))
    weekly = weekly_revenue(con)
    result = repurchase.run_repurchase(con, settings)
    assert result.scores["auc"].between(0.4, 1).all()
    assert result.today["probability"].between(0, 1).all()
    store_results(con, weekly, forecast.run_backtest(weekly, settings), result)
    rows = powerbi.export_tables(con, settings)
    values = powerbi.expected_values(con, settings)
    year_2 = kpi(con, settings.year_2_start, settings.year_2_end)
    con.close()
    return settings, rows, values, year_2


def test_every_dashboard_page_opens(finished, monkeypatch):
    from streamlit.testing.v1 import AppTest

    settings, _, _, year_2 = finished
    monkeypatch.setenv("RETAIL_BI_WAREHOUSE", str(settings.warehouse_path))
    app = AppTest.from_file(str(ROOT / "app" / "dashboard.py"), default_timeout=60).run()
    assert not app.exception
    assert app.metric[0].value == f"£{year_2['net_revenue']:,.0f}"

    app.selectbox[1].set_value("France").run()
    assert not app.exception
    assert app.metric[0].value != f"£{year_2['net_revenue']:,.0f}"
    for page in app.sidebar.radio[0].options:
        app.sidebar.radio[0].set_value(page).run()
        assert not app.exception, page


def test_dashboard_explains_a_missing_warehouse(monkeypatch, tmp_path):
    from streamlit.testing.v1 import AppTest

    monkeypatch.setenv("RETAIL_BI_WAREHOUSE", str(tmp_path / "missing.duckdb"))
    app = AppTest.from_file(str(ROOT / "app" / "dashboard.py"), default_timeout=60).run()
    assert "python -m retail_bi run" in app.error[0].value


def test_dax_only_uses_columns_that_are_exported(finished):
    settings, rows, _, _ = finished
    dax = (ROOT / "powerbi" / "measures.dax").read_text(encoding="utf-8")
    measures = set(re.findall(r"MEASURE fact_sales\[(.+?)\]", dax))
    used = set(re.findall(r"\b((?:fact|dim)_\w+)\[(.+?)\]", dax))
    assert len(measures) == 16
    for table, column in used:
        if table == "fact_sales" and column in measures:
            continue
        exported = pd.read_parquet(settings.powerbi_dir / "data" / f"{table}.parquet")
        assert column in exported.columns, f"{table}[{column}]"
        assert len(exported) == rows[table]
    assert dax.count("(") == dax.count(")")


def test_each_general_measure_has_a_control_value(finished):
    _, _, values, year_2 = finished
    dax = (ROOT / "powerbi" / "measures.dax").read_text(encoding="utf-8")
    measures = set(re.findall(r"MEASURE fact_sales\[(.+?)\]", dax))
    assert measures - set(values["measure"]) == {"Cohort size", "Cohort retention"}
    table = values.set_index("measure")
    assert table.loc["Net revenue", "Year 2"] == pytest.approx(year_2["net_revenue"])
