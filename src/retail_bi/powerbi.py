"""Files for the Power BI report: the star schema in Parquet and the control values.

Parquet keeps the types, so a French Power BI does not misread decimal points and dates.
"""

import logging
from datetime import date

import duckdb
import pandas as pd

from retail_bi.config import Settings
from retail_bi.warehouse import kpi

log = logging.getLogger(__name__)

# Money is written as a floating number: every tool reads it, and 15 digits are plenty here.
EXPORTS = {
    "fact_sales": """
        SELECT * REPLACE (
            CAST(unit_price AS DOUBLE) AS unit_price, CAST(amount AS DOUBLE) AS amount)
        FROM fact_sales ORDER BY sale_date, line_id""",
    "dim_date": "SELECT * FROM dim_date ORDER BY date",
    "dim_product": "SELECT * FROM dim_product ORDER BY product_key",
    "dim_country": "SELECT country_key, country, region FROM dim_country ORDER BY country_key",
    "dim_customer": """
        SELECT dim_customer.*, round(probability, 4) AS buy_again_probability
        FROM dim_customer LEFT JOIN customer_probability USING (customer_key)
        ORDER BY customer_key""",
    "forecast": "SELECT * FROM forecast_weeks ORDER BY week_start",
    "reconciliation": """
        SELECT step, label, CAST(lines AS BIGINT) AS lines, CAST(amount AS DOUBLE) AS amount
        FROM v_reconciliation ORDER BY step""",
}

# DAX measure -> column of the SQL macro kpi().
MEASURES = {
    "Net revenue": "net_revenue",
    "Gross sales": "gross_sales",
    "Returns value": "returns_value",
    "Return rate": "return_rate",
    "Orders": "orders",
    "Average order value": "average_order_value",
    "Units sold": "units_sold",
    "Active customers": "active_customers",
    "New customers": "new_customers",
    "Repeat customers": "repeat_customers",
    "Repeat rate": "repeat_rate",
    "Unidentified share": "unidentified_share",
}


def export_tables(con: duckdb.DuckDBPyConnection, settings: Settings) -> dict[str, int]:
    """Write one Parquet file per table and return the number of rows of each one."""
    folder = settings.powerbi_dir / "data"
    folder.mkdir(parents=True, exist_ok=True)
    rows = {}
    for name, query in EXPORTS.items():
        path = folder / f"{name}.parquet"
        con.execute(f"COPY ({query}) TO '{path.as_posix()}' (FORMAT parquet, COMPRESSION snappy)")
        rows[name] = con.sql(f"SELECT count(*) FROM '{path.as_posix()}'").fetchall()[0][0]
    log.info("Power BI tables written to %s", folder)
    return rows


def expected_values(con: duckdb.DuckDBPyConnection, settings: Settings) -> pd.DataFrame:
    """Value that each DAX measure must show, for several filters. One column per filter."""
    year_2 = {"date_from": settings.year_2_start, "date_to": settings.year_2_end}
    selections = {
        "No filter": {},
        "Year 2": year_2,
        "November 2011": {"date_from": date(2011, 11, 1), "date_to": date(2011, 12, 1)},
        "Year 2, France": {**year_2, "country": "France"},
        "Year 2, Champions": {**year_2, "segment": "Champions"},
    }
    values = {
        label: {measure: kpi(con, **filters)[column] for measure, column in MEASURES.items()}
        for label, filters in selections.items()
    }
    for label, filters in selections.items():
        previous = _previous_year(con, filters) if "date_from" in filters else float("nan")
        values[label]["Net revenue previous year"] = previous
        values[label]["Net revenue growth"] = values[label]["Net revenue"] / previous - 1
    table = pd.DataFrame(values).rename_axis("measure")
    return table.round(6).reset_index()


def _previous_year(con: duckdb.DuckDBPyConnection, filters: dict) -> float:
    """Net revenue of the same period one year earlier, with the same other filters."""
    moved = {
        name: value.replace(year=value.year - 1) if isinstance(value, date) else value
        for name, value in filters.items()
    }
    return kpi(con, **moved)["net_revenue"]


def expected_cohorts(con: duckdb.DuckDBPyConnection) -> pd.DataFrame:
    """Control values for the retention matrix: three cohorts, first six months."""
    return con.sql("""
        SELECT cohort_month, months_since_first_order, customers, cohort_size,
               round(retention, 6) AS retention
        FROM v_cohort_retention
        WHERE cohort_month IN (DATE '2010-01-01', DATE '2010-09-01', DATE '2011-03-01')
          AND months_since_first_order <= 6
        ORDER BY ALL""").df()
