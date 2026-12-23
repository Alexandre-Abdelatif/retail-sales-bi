"""Build the star schema in DuckDB by running the SQL files in order."""

import logging
from datetime import date
from decimal import Decimal
from importlib.resources import files
from pathlib import Path

import duckdb
import pandas as pd

from retail_bi.config import Settings
from retail_bi.data import DataError

log = logging.getLogger(__name__)

SQL_VARIABLES = (
    "overlap_start",
    "year_1_start",
    "year_2_start",
    "year_2_end",
    "snapshot_date",
    "first_full_week",
    "last_full_week",
)


def build(
    raw: pd.DataFrame, settings: Settings, path: str = ":memory:"
) -> duckdb.DuckDBPyConnection:
    """Load the raw rows, run every SQL file and check the result."""
    if path != ":memory:":
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Path(path).unlink(missing_ok=True)
    con = duckdb.connect(path)
    for name in SQL_VARIABLES:
        con.execute(f"SET VARIABLE {name} = ?::DATE", [getattr(settings, name)])
    con.execute("SET VARIABLE first_sheet = ?", [sorted(raw["source_sheet"].unique())[0]])
    con.register("raw_lines", raw)
    folder = files("retail_bi") / "sql"
    for script in sorted(entry.name for entry in folder.iterdir() if entry.name.endswith(".sql")):
        log.info("Running %s", script)
        con.execute((folder / script).read_text(encoding="utf-8"))
    con.unregister("raw_lines")
    try:
        check(con)
    except DataError:
        con.close()
        if path != ":memory:":
            Path(path).unlink()  # never leave a wrong warehouse behind
        raise
    return con


def scalar(con: duckdb.DuckDBPyConnection, query: str, values: list | None = None) -> object:
    """Return the single value of a query."""
    return con.execute(query, values or []).fetchall()[0][0]


def reconciliation_gap(con: duckdb.DuckDBPyConnection) -> tuple[int, Decimal]:
    """Lines and pounds left unexplained between the workbook and the reports."""
    return con.execute("""
        SELECT
            sum(lines) FILTER (WHERE step < 12) - sum(lines) FILTER (WHERE step = 12),
            sum(amount) FILTER (WHERE step < 12) - sum(amount) FILTER (WHERE step = 12)
        FROM v_reconciliation""").fetchall()[0]


def check(con: duckdb.DuckDBPyConnection) -> None:
    """Stop the run if a line is not covered by a rule or if the totals do not agree."""
    unknown = con.execute("""
        SELECT category, invoice_no, stock_code, quantity, unit_price
        FROM classified_lines WHERE category LIKE 'unknown%' LIMIT 1""").fetchall()
    if unknown:
        raise DataError(f"A line is not covered by the cleaning rules: {unknown[0]}")
    if scalar(con, OVERLAP_DIFFERENCES):
        raise DataError("The days present in both sheets are not identical.")
    lines, amount = reconciliation_gap(con)
    if lines or amount:
        raise DataError(f"Reconciliation gap: {lines} lines, {amount} pounds.")


# Lines of the shared days that are not in both sheets the same number of times.
OVERLAP_DIFFERENCES = """
    WITH shared AS (
        SELECT
            is_overlap, invoice_no, stock_code, description, quantity, invoice_ts, unit_price,
            customer_id, country
        FROM stg_lines
        WHERE invoice_ts >= getvariable('overlap_start')
          AND invoice_ts <= (SELECT max(invoice_ts) FROM stg_lines WHERE is_overlap)
    )
    SELECT count(*) FROM (
        SELECT * EXCLUDE (is_overlap) FROM shared
        GROUP BY ALL
        HAVING count(*) FILTER (WHERE is_overlap) <> count(*) FILTER (WHERE NOT is_overlap)
    )"""


def kpi(
    con: duckdb.DuckDBPyConnection,
    date_from: date | None = None,
    date_to: date | None = None,
    country: str | None = None,
    segment: str | None = None,
) -> dict[str, float]:
    """All KPIs for one selection, as defined in sql/06_kpis.sql. `date_to` is excluded."""
    cursor = con.execute(
        "SELECT * FROM kpi(?::DATE, ?::DATE, ?::VARCHAR, ?::VARCHAR)",
        [date_from, date_to, country, segment],
    )
    names = [column[0] for column in cursor.description]
    [values] = cursor.fetchall()
    return {
        name: float("nan") if value is None else float(value)
        for name, value in zip(names, values, strict=True)
    }
