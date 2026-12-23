"""Run everything in order: warehouse, analysis, tables, charts, Power BI files, acceptance."""

import json
import logging

import duckdb
import pandas as pd

from retail_bi import acceptance, charts, checks, data, forecast, powerbi, repurchase, segmentation
from retail_bi.config import Settings
from retail_bi.warehouse import build, kpi

log = logging.getLogger(__name__)


def weekly_revenue(con: duckdb.DuckDBPyConnection) -> pd.Series:
    """Net revenue of each full week, closed weeks included as zero."""
    frame = con.sql(
        "SELECT week_start, CAST(net_revenue AS DOUBLE) AS net_revenue FROM v_week ORDER BY 1"
    ).df()
    return frame.set_index("week_start")["net_revenue"]


def store_results(
    con: duckdb.DuckDBPyConnection,
    weekly: pd.Series,
    backtest: forecast.Backtest,
    prediction: repurchase.RepurchaseResult,
) -> None:
    """Add the forecast and the customer probabilities to the warehouse."""
    actual = weekly.rename("actual").reset_index()
    weeks = pd.concat([actual, backtest.forecast], ignore_index=True)  # noqa: F841 (read by SQL)
    today = prediction.today[["customer_key", "probability"]]  # noqa: F841 (read by SQL)
    con.execute("""
        CREATE OR REPLACE TABLE forecast_weeks AS
        SELECT CAST(week_start AS DATE) AS week_start, actual, forecast, low, high
        FROM weeks ORDER BY week_start""")
    con.execute("CREATE OR REPLACE TABLE customer_probability AS SELECT * FROM today")
    scores = backtest.scores  # noqa: F841 (read by SQL)
    con.execute("CREATE OR REPLACE TABLE forecast_scores AS SELECT * FROM scores")


def _december_error(weekly: pd.Series) -> float:
    """Error of the baseline on the four weeks from 6 December 2010, not in the rolling test."""
    values = weekly.to_numpy()
    season = forecast.SEASON
    return float(abs(values[season : season + 4] - values[:4]).sum() / values[season:][:4].sum())


def _duplicates(con: duckdb.DuckDBPyConnection) -> dict[str, float]:
    """Identical lines inside an invoice. They are kept; this is what removing them would change."""
    lines, amount = con.sql("""
        SELECT count(*), CAST(sum(amount) AS DOUBLE)
        FROM (
            SELECT amount, row_number() OVER (
                PARTITION BY invoice_no, stock_code, description, quantity, invoice_ts, unit_price
            ) AS copy
            FROM classified_lines WHERE category IN ('sale', 'return')
        ) WHERE copy > 1""").fetchall()[0]
    groups, same_quantity = con.sql("""
        SELECT count(*), count(*) FILTER (WHERE quantities = 1)
        FROM (
            SELECT count(DISTINCT quantity) AS quantities FROM fact_sales WHERE line_type = 'sale'
            GROUP BY invoice_no, product_key, unit_price HAVING count(*) > 1
        )""").fetchall()[0]
    return {
        "lines": lines,
        "net_revenue": amount,
        "product_repeated_in_an_invoice": groups,
        "of_which_same_quantity": same_quantity,
    }


def summarise(
    con: duckdb.DuckDBPyConnection,
    settings: Settings,
    weekly: pd.Series,
    backtest: forecast.Backtest,
    prediction: repurchase.RepurchaseResult,
    kmeans: dict,
) -> dict:
    """Key figures quoted in the documentation."""
    year_1 = kpi(con, settings.year_1_start, settings.year_2_start)
    year_2 = kpi(con, settings.year_2_start, settings.year_2_end)
    accounts = con.sql("""
        SELECT
            count(*) AS customers,
            CAST(sum(year_1) AS DOUBLE) AS year_1,
            CAST(sum(year_2) AS DOUBLE) AS year_2,
            count(*) FILTER (WHERE change < -0.3) AS down_30_percent,
            CAST(sum(year_1 - year_2) FILTER (WHERE change < -0.3) AS DOUBLE) AS lost_on_them
        FROM v_key_accounts""").df()
    at_risk = con.sql("""
        SELECT
            count(DISTINCT customer_key) AS customers,
            CAST(sum(amount) FILTER (WHERE comparison_year = 'Year 1') AS DOUBLE) AS year_1,
            CAST(sum(amount) FILTER (WHERE comparison_year = 'Year 2') AS DOUBLE) AS year_2
        FROM fact_sales
        JOIN dim_customer USING (customer_key)
        JOIN dim_date ON dim_date.date = fact_sales.sale_date
        WHERE segment = 'At risk'""").df()
    past = segmentation.past_segments(con, settings)
    returned = past[(past["segment"] == "At risk") & (past["bought"] == 1)]
    revenue_per_customer = float(returned["next_revenue"].mean())
    regained = int(at_risk["customers"].iloc[0] * settings.reactivation_gain)
    return {
        "all": kpi(con),
        "year_1": year_1,
        "year_2": year_2,
        "autumn_share_year_2": con.sql("""
            SELECT CAST(
                sum(amount) FILTER (WHERE month_number IN (9, 10, 11)) / sum(amount) AS DOUBLE)
            FROM fact_sales JOIN dim_date ON dim_date.date = fact_sales.sale_date
            WHERE comparison_year = 'Year 2'""").fetchall()[0][0],
        "duplicates_kept": _duplicates(con),
        "key_accounts": accounts.iloc[0].to_dict(),
        "at_risk_today": at_risk.iloc[0].to_dict(),
        "at_risk_who_returned": {
            "customers": len(returned),
            "revenue_per_customer": revenue_per_customer,
        },
        "reactivation_scenario": {
            "customers": regained,
            "revenue": regained * revenue_per_customer,
        },
        "retention_after_first_month": con.sql("""
            SELECT sum(customers) / sum(cohort_size) FROM v_cohort_retention
            WHERE months_since_first_order > 0 AND cohort_month > DATE '2009-12-01'
        """).fetchall()[0][0],
        "forecast": {
            "best_on_choice_period": backtest.best_first,
            "chosen": backtest.chosen,
            "interval_coverage_on_test": backtest.coverage,
            "december_2010_wape": _december_error(weekly),
            "next_weeks": float(backtest.forecast["forecast"].sum()),
        },
        "repurchase_model": prediction.chosen,
        "kmeans": kmeans,
    }


def _rounded(value: object) -> object:
    """Round every number of a nested dictionary, so that the file is stable and readable."""
    if isinstance(value, dict):
        return {key: _rounded(item) for key, item in value.items()}
    return round(value, 4) if isinstance(value, float) else value


def run(settings: Settings) -> bool:
    """Reproduce every table, chart and document. Returns False if an acceptance test fails."""
    raw = data.validate(data.read_workbook(data.download(settings)), settings)
    con = build(raw, settings, str(settings.warehouse_path))

    log.info("Testing the weekly forecast")
    weekly = weekly_revenue(con)
    backtest = forecast.run_backtest(weekly, settings)
    log.info("Testing the prediction of repeat purchases")
    prediction = repurchase.run_repurchase(con, settings)
    log.info("Comparing the RFM rules with k-means")
    past = segmentation.past_segments(con, settings)
    outcome = segmentation.segment_outcome(past)
    kmeans = segmentation.compare_with_kmeans(past, settings)
    store_results(con, weekly, backtest, prediction)

    tables = {
        "reconciliation": con.sql("SELECT * FROM v_reconciliation ORDER BY step").df(),
        "kpi_by_month": con.sql("SELECT * FROM v_kpi_month ORDER BY month_start").df(),
        "growth": con.sql("SELECT * FROM v_growth ORDER BY change DESC").df(),
        "concentration": con.sql("SELECT * FROM v_concentration ORDER BY top_share").df(),
        "key_accounts": con.sql("SELECT * FROM v_key_accounts ORDER BY year_1 DESC").df(),
        "cohort_retention": con.sql("SELECT * FROM v_cohort_retention ORDER BY 1, 2").df(),
        "segment_outcome": outcome,
        "forecast_scores": backtest.scores,
        "forecast_by_horizon": backtest.by_horizon,
        "forecast_next_weeks": backtest.forecast,
        "repurchase_scores": prediction.scores,
        "repurchase_deciles": prediction.deciles,
        "repurchase_coefficients": prediction.coefficients,
    }
    settings.reports_dir.mkdir(exist_ok=True)
    for name, table in tables.items():
        numbers = table.select_dtypes("number").columns
        table.round(dict.fromkeys(numbers, 4)).to_csv(
            settings.reports_dir / f"{name}.csv", index=False, lineterminator="\n"
        )
    summary = summarise(con, settings, weekly, backtest, prediction, kmeans)
    text = json.dumps(_rounded(summary), indent=2)
    (settings.reports_dir / "summary.json").write_text(text + "\n", encoding="utf-8", newline="\n")

    log.info("Drawing the charts")
    folder = settings.docs_dir
    charts.monthly_revenue(tables["kpi_by_month"], folder / "monthly_revenue.png")
    charts.growth(tables["growth"], folder / "growth.png")
    charts.segments(outcome, folder / "segments.png")
    charts.cohorts(tables["cohort_retention"], folder / "cohorts.png")
    charts.forecast(
        con.sql("SELECT * FROM forecast_weeks ORDER BY 1").df(), folder / "forecast.png"
    )
    charts.repurchase(prediction.deciles, folder / "repurchase.png")

    rows = powerbi.export_tables(con, settings)
    powerbi.expected_values(con, settings).to_csv(
        settings.powerbi_dir / "expected_values.csv", index=False, lineterminator="\n"
    )
    powerbi.expected_cohorts(con).to_csv(
        settings.powerbi_dir / "expected_cohorts.csv", index=False, lineterminator="\n"
    )

    log.info("Running the acceptance tests")
    results = acceptance.run_tests(
        con, settings, checks.product_lines(raw, settings), backtest, rows
    )
    con.close()  # the dashboard opens the same file
    results.append(acceptance.dashboard_test(settings, summary))
    acceptance.write_report(results, settings.docs_dir / "acceptance_tests.md")
    failed = [result.code for result in results if result.status == "Failed"]
    if failed:
        log.error("Acceptance tests failed: %s", ", ".join(failed))
    else:
        log.info("All acceptance tests that can run here passed")
    return not failed
