"""Second calculation of the main KPIs, in pandas, straight from the workbook rows.

It shares no code with the SQL files. A mistake in one of the two would show up as a gap.
"""

from datetime import date
from decimal import Decimal

import pandas as pd

from retail_bi.config import Settings

PRODUCT = r"\d{5}[A-Z]*|DCGS[0-9A-Z]+|PADS|SP1002"


def _pence(raw: pd.DataFrame) -> pd.Series:
    """Amounts as whole tenths of a penny, because some prices have three decimals."""
    return raw["quantity"].astype("int64") * (raw["unit_price"] * 1000).round().astype("int64")


def _drop_same_day_reversals(lines: pd.DataFrame, manual: pd.DataFrame) -> pd.DataFrame:
    """Remove each cancellation of the day together with the sale it cancels."""
    known = lines[lines["customer_id"].notna()].sort_values(["invoice_ts", "position"])
    known = known.assign(units=known["quantity"].abs())
    key = ["customer_id", "code", "unit_price", "day", "units"]
    known["rank"] = known.groupby([*key, "cancelled"]).cumcount()
    pairs = known[~known["cancelled"]].merge(
        known[known["cancelled"]], on=[*key, "rank"], suffixes=("", "_credit")
    )
    pairs = pairs[pairs["invoice_ts"] <= pairs["invoice_ts_credit"]]
    lines = lines[~lines["position"].isin([*pairs["position"], *pairs["position_credit"]])]

    alone = lines[lines["order_lines"].eq(1) & lines["amount"].gt(0)]
    credits = manual.assign(amount=-manual["amount"])
    typed = alone.merge(credits, on=["customer_id", "day", "amount"], suffixes=("", "_credit"))
    typed = typed[typed["invoice_ts"] <= typed["invoice_ts_credit"]]
    return lines[~lines["position"].isin(typed["position"])]


def product_lines(raw: pd.DataFrame, settings: Settings) -> pd.DataFrame:
    """Sales and returns of products, cleaned with the documented rules."""
    first_sheet = raw["source_sheet"].min()
    repeated = (raw["source_sheet"] == first_sheet) & (
        raw["invoice_ts"] >= pd.Timestamp(settings.overlap_start)
    )
    rows = raw[~repeated].reset_index(drop=True)
    rows["position"] = rows.index
    rows["code"] = rows["stock_code"].str.strip().str.upper()
    rows["day"] = rows["invoice_ts"].dt.normalize()
    rows["cancelled"] = rows["invoice_no"].str.startswith("C")
    rows["amount"] = _pence(rows)
    rows["order_lines"] = rows.groupby("invoice_no")["invoice_no"].transform("size")
    manual = rows[rows["code"].eq("M") & rows["cancelled"] & rows["customer_id"].notna()]
    lines = rows[rows["code"].str.fullmatch(PRODUCT) & (rows["unit_price"] > 0)]
    return _drop_same_day_reversals(lines, manual)


def kpis_in_pandas(
    lines: pd.DataFrame, date_from: date | None = None, date_to: date | None = None
) -> dict[str, float]:
    """Same KPIs as the SQL macro, for a period."""
    if date_from:
        lines = lines[lines["day"] >= pd.Timestamp(date_from)]
    if date_to:
        lines = lines[lines["day"] < pd.Timestamp(date_to)]
    sales, returns = lines[~lines["cancelled"]], lines[lines["cancelled"]]
    orders = sales.groupby("customer_id")["invoice_no"].nunique()
    gross, back = int(sales["amount"].sum()), int(returns["amount"].sum())
    return {
        "net_revenue": float(Decimal(gross + back) / 1000),
        "gross_sales": float(Decimal(gross) / 1000),
        "returns_value": float(Decimal(-back) / 1000),
        "orders": sales["invoice_no"].nunique(),
        "units_sold": int(sales["quantity"].sum()),
        "active_customers": len(orders),
        "repeat_customers": int((orders >= 2).sum()),
    }
