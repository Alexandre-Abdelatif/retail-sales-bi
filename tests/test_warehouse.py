from decimal import Decimal

import pytest

from conftest import HAND_MADE, SHEET_1, SHEET_2, UK, make_raw
from retail_bi import data
from retail_bi.checks import kpis_in_pandas, product_lines
from retail_bi.data import DataError
from retail_bi.warehouse import build, kpi, reconciliation_gap, scalar


def test_each_rule_catches_its_line(con):
    found = dict(
        con.execute("SELECT category, count(*) FROM classified_lines GROUP BY 1").fetchall()
    )
    assert found == {
        "sale": 5,
        "return": 1,
        "sheet overlap": 1,
        "same-day reversal": 4,
        "shipping": 1,
        "fees": 1,
        "bad debt": 1,
        "manual entry": 1,
        "discount": 1,
        "gift voucher": 1,
        "zero price": 1,
    }


def test_kpis_match_a_calculation_by_hand(con):
    values = kpi(con)
    assert values["gross_sales"] == 260
    assert values["returns_value"] == 10
    assert values["net_revenue"] == 250
    assert values["return_rate"] == pytest.approx(10 / 260)
    assert values["orders"] == 5
    assert values["average_order_value"] == 52
    assert values["units_sold"] == 26
    assert values["active_customers"] == 2
    assert values["repeat_customers"] == 1  # customer 2 has one real order only
    assert values["unidentified_share"] == pytest.approx(60 / 250)


def test_filters_change_the_customer_figures(con, settings):
    year_2 = kpi(con, settings.year_2_start, settings.year_2_end)
    assert year_2["net_revenue"] == 130
    assert year_2["active_customers"] == 2
    assert year_2["new_customers"] == 1
    assert year_2["repeat_customers"] == 0
    assert kpi(con, country="France")["net_revenue"] == 40
    empty = kpi(con, country="Atlantis")
    assert empty["net_revenue"] == 0 and empty["return_rate"] != empty["return_rate"]


def test_reconciliation_is_exact(con):
    assert reconciliation_gap(con) == (0, 0)
    total = scalar(con, "SELECT amount FROM v_reconciliation WHERE step = 0")
    assert total == sum(Decimal(str(row[4])) * Decimal(str(row[6])) for row in HAND_MADE)


def test_growth_parts_add_up(con):
    change, years = con.execute("""
        SELECT sum(change), (SELECT max(net_revenue) FILTER (WHERE comparison_year = 'Year 2')
                                  - max(net_revenue) FILTER (WHERE comparison_year = 'Year 1')
                             FROM v_year)
        FROM v_growth""").fetchall()[0]
    assert change == years == 130 - 120


def test_code_and_description_are_normalised(con):
    products = con.execute("SELECT stock_code, product FROM dim_product ORDER BY 1").fetchall()
    assert products == [("10001", "RED MUG"), ("10002A", "BLUE MUG"), ("10003", "BASKET")]


def test_cohort_months(con):
    rows = con.execute("""
        SELECT months_since_first_order, customers, retention FROM v_cohort_retention
        WHERE cohort_month = DATE '2010-01-01' ORDER BY 1""").fetchall()
    assert rows == [(0, 1, 1.0), (2, 1, 1.0), (11, 1, 1.0)]


def test_a_return_on_a_later_day_is_not_a_reversal(settings):
    raw = make_raw(
        [
            (SHEET_1, "400001", "10001", "MUG", 5, "2010-01-05 10:00", 2.0, 1, UK),
            (SHEET_1, "C400002", "10001", "MUG", -5, "2010-01-06 10:00", 2.0, 1, UK),
        ]
    )
    values = kpi(build(raw, settings))
    assert values["gross_sales"] == 10 and values["returns_value"] == 10


def test_one_cancellation_removes_one_of_two_equal_sales(settings):
    raw = make_raw(
        [
            (SHEET_1, "400001", "10001", "MUG", 5, "2010-01-05 10:00", 2.0, 1, UK),
            (SHEET_1, "400001", "10001", "MUG", 5, "2010-01-05 10:00", 2.0, 1, UK),
            (SHEET_1, "C400002", "10001", "MUG", -5, "2010-01-05 11:00", 2.0, 1, UK),
        ]
    )
    values = kpi(build(raw, settings))
    assert values["gross_sales"] == 10 and values["returns_value"] == 0


def test_unknown_code_stops_the_run(settings, tmp_path):
    raw = make_raw([(SHEET_1, "400001", "??", "?", 1, "2010-01-05 10:00", 2.0, 1, UK)])
    path = tmp_path / "warehouse.duckdb"
    with pytest.raises(DataError, match="not covered"):
        build(raw, settings, str(path))
    assert not path.exists()


def test_different_sheets_stop_the_run(settings):
    line = ("400004", "10001", "MUG", 3, "2010-12-02 10:00", 10.0, 1, UK)
    changed = ("400004", "10001", "MUG", 4, "2010-12-02 10:00", 10.0, 1, UK)
    with pytest.raises(DataError, match="not identical"):
        build(make_raw([(SHEET_1, *line), (SHEET_2, *changed)]), settings)


def test_sql_and_pandas_agree_on_random_orders(shop, shop_raw, settings):
    lines = product_lines(shop_raw, settings)
    for period in ((None, None), (settings.year_2_start, settings.year_2_end)):
        in_sql = kpi(shop, *period)
        for name, value in kpis_in_pandas(lines, *period).items():
            assert in_sql[name] == pytest.approx(value, abs=1e-6), name
    assert scalar(shop, "SELECT count(*) FROM same_day_reversals") > 20


@pytest.mark.parametrize(
    ("column", "value", "message"),
    [
        ("invoice_no", "12", "invoice format"),
        ("quantity", 0, "quantity of zero"),
        ("country", None, "empty values"),
    ],
)
def test_validation_refuses_unexpected_values(raw, settings, column, value, message):
    raw[column] = raw[column].astype(object)
    raw.loc[0, column] = value
    with pytest.raises(DataError, match=message):
        data.validate(raw, settings)


def test_a_changed_download_is_refused(tmp_path, settings):
    changed = type(settings)(root=tmp_path)
    changed.raw_dir.mkdir(parents=True)
    (changed.raw_dir / "online_retail_ii.zip").write_bytes(b"something else")
    with pytest.raises(DataError, match="not the expected file"):
        data.download(changed)
