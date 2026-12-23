"""Acceptance tests of docs/requirements.md, run on the real data at the end of each run."""

import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path

import duckdb
import pandas as pd

from retail_bi import forecast, repurchase
from retail_bi.checks import kpis_in_pandas
from retail_bi.config import Settings
from retail_bi.warehouse import OVERLAP_DIFFERENCES, kpi, reconciliation_gap, scalar

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Result:
    """Outcome of one acceptance test."""

    code: str
    criterion: str
    status: str  # Passed, Failed or Not run
    evidence: str


def _result(code: str, criterion: str, passed: bool, evidence: str) -> Result:
    log.info("%s %s: %s", code, "passed" if passed else "FAILED", criterion)
    return Result(code, criterion, "Passed" if passed else "Failed", evidence)


def _reconciliation(con: duckdb.DuckDBPyConnection) -> Result:
    lines, amount = reconciliation_gap(con)
    start, end = (
        scalar(con, "SELECT amount FROM v_reconciliation WHERE step = ?", [step])
        for step in (0, 12)
    )
    return _result(
        "AT1",
        "The workbook total is explained down to net revenue, to the penny",
        lines == 0 and amount == 0,
        f"£{start:,.2f} to £{end:,.2f}; unexplained: {lines} lines, £{amount:.2f}",
    )


def _overlap(con: duckdb.DuckDBPyConnection) -> Result:
    differences = scalar(con, OVERLAP_DIFFERENCES)
    removed = scalar(con, "SELECT count(*) FROM classified_lines WHERE category = 'sheet overlap'")
    return _result(
        "AT2",
        "The days present in both sheets are identical and counted once",
        differences == 0 and removed > 0,
        f"{removed:,} repeated lines removed, {differences} differences between the sheets",
    )


def _categories(con: duckdb.DuckDBPyConnection) -> Result:
    lines, distinct, unknown = con.execute("""
        SELECT count(*), count(DISTINCT line_id), count(*) FILTER (WHERE category LIKE 'unknown%')
        FROM classified_lines""").fetchall()[0]
    return _result(
        "AT3",
        "Each source line has exactly one category and none is unknown",
        lines == distinct and unknown == 0,
        f"{lines:,} lines, {unknown} unknown",
    )


def _second_calculation(
    con: duckdb.DuckDBPyConnection, settings: Settings, lines: pd.DataFrame
) -> Result:
    periods = [
        (None, None),
        (settings.year_1_start, settings.year_2_start),
        (settings.year_2_start, settings.year_2_end),
    ]
    compared, gaps = 0, 0
    for period in periods:
        in_sql = kpi(con, *period)
        for name, value in kpis_in_pandas(lines, *period).items():
            compared += 1
            gaps += abs(in_sql[name] - value) > 0.001
    return _result(
        "AT4",
        "The KPIs match a second calculation in pandas, written separately from the SQL",
        gaps == 0,
        f"{compared} values compared over 3 periods, {gaps} gaps",
    )


def _star_schema(con: duckdb.DuckDBPyConnection) -> Result:
    problems = 0
    for table, key, fact_key in (
        ("dim_date", "date", "sale_date"),
        ("dim_product", "product_key", "product_key"),
        ("dim_customer", "customer_key", "customer_key"),
        ("dim_country", "country_key", "country_key"),
    ):
        problems += scalar(con, f"SELECT count(*) - count(DISTINCT {key}) FROM {table}")
        problems += scalar(
            con,
            f"SELECT count(*) FROM fact_sales WHERE {fact_key} NOT IN (SELECT {key} FROM {table})",
        )
    return _result(
        "AT5",
        "Dimension keys are unique and every sales line finds its four dimensions",
        problems == 0,
        f"4 dimensions checked, {problems} problems",
    )


def _totals(con: duckdb.DuckDBPyConnection) -> Result:
    total = scalar(con, "SELECT sum(amount) FROM fact_sales")
    splits = {
        "month": "SELECT sum(net_revenue) FROM v_kpi_month",
        "country": "SELECT sum(amount) FROM fact_sales JOIN dim_country USING (country_key)",
        "product": "SELECT sum(amount) FROM fact_sales JOIN dim_product USING (product_key)",
        "segment": "SELECT sum(amount) FROM fact_sales JOIN dim_customer USING (customer_key)",
    }
    wrong = [name for name, query in splits.items() if scalar(con, query) != total]
    return _result(
        "AT6",
        "Totals by month, country, product and segment all give the same net revenue",
        not wrong,
        f"£{total:,.2f} four times" if not wrong else f"Different by: {', '.join(wrong)}",
    )


def _partial_month(con: duckdb.DuckDBPyConnection) -> Result:
    partial = con.execute(
        "SELECT strftime(month_start, '%Y-%m') FROM v_kpi_month WHERE NOT is_complete_month"
    ).fetchall()
    months = con.execute("""
        SELECT count(DISTINCT month_start) FROM dim_date
        WHERE comparison_year <> 'Outside' GROUP BY comparison_year""").fetchall()
    return _result(
        "AT7",
        "December 2011 is flagged as partial and left out of year-on-year comparisons",
        partial == [("2011-12",)] and months == [(12,), (12,)],
        "Partial: 2011-12; the two years compared have 12 full months each",
    )


def _cohorts(con: duckdb.DuckDBPyConnection) -> Result:
    in_cohorts, lowest, highest = con.execute("""
        SELECT
            sum(customers) FILTER (WHERE months_since_first_order = 0),
            min(retention) FILTER (WHERE months_since_first_order = 0),
            max(retention)
        FROM v_cohort_retention""").fetchall()[0]
    customers = scalar(
        con, "SELECT count(*) FROM dim_customer WHERE first_order_date < DATE '2011-12-01'"
    )
    return _result(
        "AT8",
        "Each customer is in one cohort, and retention is 100% in the first month",
        in_cohorts == customers and lowest == 1 and highest == 1,
        f"{customers:,} customers in 24 cohorts",
    )


def _segments(con: duckdb.DuckDBPyConnection) -> Result:
    customers = scalar(con, "SELECT count(*) FROM dim_customer WHERE first_order_date IS NOT NULL")
    segmented, distinct = con.execute(
        "SELECT count(segment), count(DISTINCT customer_key) FROM customer_rfm"
    ).fetchall()[0]
    return _result(
        "AT9",
        "Each customer with an order has exactly one segment",
        customers == segmented == distinct,
        f"{segmented:,} customers in 6 segments",
    )


def _forecast(backtest: forecast.Backtest) -> Result:
    weeks = backtest.errors.groupby("period")["week"].agg(["min", "max"])
    scores = backtest.scores.set_index(["period", "model"])["wape"]
    chosen, baseline = (scores["test", name] for name in (backtest.chosen, forecast.BASELINE))
    separate = weeks.loc["choice", "max"] < weeks.loc["test", "min"]
    return _result(
        "AT10",
        "The forecast method is tested on later weeks than those used to choose it, "
        "and replaces the same week last year only if it beats it on both",
        bool(separate and chosen <= baseline),
        f"Method kept: {backtest.chosen.lower()}. Test weeks start on "
        f"{weeks.loc['test', 'min']:%d %B %Y}; error {chosen:.1%}, baseline {baseline:.1%}",
    )


def _no_future(con: duckdb.DuckDBPyConnection, settings: Settings) -> Result:
    """Delete every line after the cut-off: what is known on that date must not move."""
    before = repurchase.snapshot(con, settings.test_cutoff, settings)
    con.execute("BEGIN")
    con.execute("DELETE FROM fact_sales WHERE sale_date >= ?", [settings.test_cutoff])
    after = repurchase.snapshot(con, settings.test_cutoff, settings)
    con.execute("ROLLBACK")
    columns = ["customer_key", *repurchase.FEATURES, "segment"]
    same = before[columns].equals(after[columns])
    last = max(settings.training_cutoffs) + timedelta(days=settings.window_days)
    return _result(
        "AT11",
        "The purchase prediction uses no information from after its cut-off date",
        same and last <= settings.test_cutoff,
        f"{len(before):,} customers unchanged after deleting all later lines",
    )


def _exports(con: duckdb.DuckDBPyConnection, rows: dict[str, int]) -> Result:
    names = ("fact_sales", "dim_date", "dim_product", "dim_customer", "dim_country")
    wrong = [n for n in names if scalar(con, f"SELECT count(*) FROM {n}") != rows[n]]
    return _result(
        "AT12",
        "The Power BI files hold the same number of rows as the star schema",
        not wrong,
        f"5 tables, {rows['fact_sales']:,} sales lines",
    )


def run_tests(
    con: duckdb.DuckDBPyConnection,
    settings: Settings,
    lines: pd.DataFrame,
    backtest: forecast.Backtest,
    exported_rows: dict[str, int],
) -> list[Result]:
    """Every test that reads the warehouse."""
    tests: list[Callable[[], Result]] = [
        lambda: _reconciliation(con),
        lambda: _overlap(con),
        lambda: _categories(con),
        lambda: _second_calculation(con, settings, lines),
        lambda: _star_schema(con),
        lambda: _totals(con),
        lambda: _partial_month(con),
        lambda: _cohorts(con),
        lambda: _segments(con),
        lambda: _forecast(backtest),
        lambda: _no_future(con, settings),
        lambda: _exports(con, exported_rows),
    ]
    return [test() for test in tests]


def dashboard_test(settings: Settings, summary: dict) -> Result:
    """Open each dashboard page without a browser and read the figures it shows."""
    from streamlit.testing.v1 import AppTest

    app = AppTest.from_file(str(settings.root / "app" / "dashboard.py"), default_timeout=60).run()
    shown = {metric.label: metric.value for metric in app.metric}
    expected = f"£{summary['year_2']['net_revenue']:,.0f}"
    errors = len(app.exception)
    pages = app.sidebar.radio[0].options
    for page in pages[1:]:
        app.sidebar.radio[0].set_value(page)
        app.run()
        errors += len(app.exception)
    return _result(
        "AT13",
        "Every dashboard page opens, and its net revenue is the one of the SQL views",
        errors == 0 and shown.get("Net revenue") == expected,
        f"{len(pages)} pages, {errors} errors; net revenue of year 2: {shown.get('Net revenue')}",
    )


def write_report(results: list[Result], path: Path) -> None:
    """Write docs/acceptance_tests.md from the results."""
    not_run = Result(
        "AT14",
        "Each DAX measure shows the control value computed in SQL",
        "Not run",
        "Power BI Desktop is not available here. To do by hand with `powerbi/measures.dax`",
    )
    rows = [
        f"| {r.code} | {r.criterion} | {r.status} | {r.evidence} |" for r in [*results, not_run]
    ]
    text = [
        "# Acceptance tests",
        "",
        "Written by `python -m retail_bi run`, which runs these checks on the full data. "
        "The criteria come from [requirements.md](requirements.md).",
        "",
        "The author ran them. No business user has signed them off.",
        "",
        "| Test | Criterion | Result | Evidence |",
        "|---|---|---|---|",
        *rows,
        "",
    ]
    path.write_text("\n".join(text), encoding="utf-8", newline="\n")
