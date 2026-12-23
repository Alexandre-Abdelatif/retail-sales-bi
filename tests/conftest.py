"""Small invented datasets. Nothing is downloaded."""

import numpy as np
import pandas as pd
import pytest

from retail_bi.config import Settings
from retail_bi.data import validate
from retail_bi.warehouse import build

SHEET_1, SHEET_2 = "Year 2009-2010", "Year 2010-2011"
COLUMNS = [
    "source_sheet",
    "invoice_no",
    "stock_code",
    "description",
    "quantity",
    "invoice_ts",
    "unit_price",
    "customer_id",
    "country",
]


def make_raw(rows: list[tuple]) -> pd.DataFrame:
    raw = pd.DataFrame(rows, columns=COLUMNS)
    raw.insert(1, "source_row", range(2, len(raw) + 2))
    raw["invoice_ts"] = pd.to_datetime(raw["invoice_ts"])
    raw["customer_id"] = raw["customer_id"].astype("float64")
    return validate(raw, Settings())


@pytest.fixture
def settings() -> Settings:
    return Settings()


UK = "United Kingdom"
# One line for each cleaning rule. Sales kept: 100 + 30 + 30 + 40 + 60 = 260. Return: 10.
HAND_MADE = [
    # Customer 1: two orders in year 1, one in year 2, and a return
    (SHEET_1, "400001", "10001", "RED MUG", 10, "2010-01-05 10:00", 10.0, 1, UK),
    (SHEET_1, "C400002", "10001", "RED MUG", -1, "2010-02-01 10:00", 10.0, 1, UK),
    (SHEET_1, "400003", "10002a", "BLUE  MUG", 3, "2010-03-01 10:00", 10.0, 1, UK),
    # The same line is in both sheets: it counts once
    (SHEET_1, "400004", "10002A", "BLUE MUG", 3, "2010-12-02 10:00", 10.0, 1, UK),
    (SHEET_2, "400004", "10002A", "BLUE MUG", 3, "2010-12-02 10:00", 10.0, 1, UK),
    # Customer 2: typed and cancelled the same day, then a real order
    (SHEET_2, "500001", "10001", "RED MUG", 9000, "2011-05-02 09:00", 10.0, 2, "France"),
    (SHEET_2, "C500002", "10001", "RED MUG", -9000, "2011-05-02 09:10", 10.0, 2, "France"),
    (SHEET_2, "500003", "10001", "RED MUG", 4, "2011-05-03 09:00", 10.0, 2, "France"),
    # Customer 2: a one-line order cancelled by a manual credit
    (SHEET_2, "500004", "10003", "BASKET", 60, "2011-06-10 15:28", 649.5, 2, "France"),
    (SHEET_2, "C500005", "M", "Manual", -1, "2011-06-10 15:31", 38970.0, 2, "France"),
    # No customer number
    (SHEET_2, "500006", "10003", "BASKET", 6, "2011-07-01 12:00", 10.0, None, UK),
    # Everything that is not a product sale
    (SHEET_2, "500006", "DOT", "DOTCOM POSTAGE", 1, "2011-07-01 12:00", 5.55, None, UK),
    (SHEET_2, "C500007", "AMAZONFEE", "AMAZON FEE", -1, "2011-07-02 12:00", 7.77, None, UK),
    (SHEET_2, "A500008", "B", "Adjust bad debt", 1, "2011-07-03 12:00", -3.0, None, UK),
    (SHEET_2, "500009", "m", "Manual", 1, "2011-07-04 12:00", 2.0, 2, "France"),
    (SHEET_2, "C500010", "D", "Discount", -1, "2011-07-05 12:00", 1.0, 2, "France"),
    (SHEET_2, "500011", "gift_0001_20", "Voucher", 1, "2011-07-06 12:00", 20.0, None, UK),
    (SHEET_2, "500012", "10001", "damaged", -5, "2011-07-07 12:00", 0.0, None, UK),
]


@pytest.fixture
def raw() -> pd.DataFrame:
    return make_raw(HAND_MADE)


@pytest.fixture
def con(raw, settings):
    connection = build(raw, settings)
    yield connection
    connection.close()


@pytest.fixture(scope="session")
def shop_raw() -> pd.DataFrame:
    """Two years of random orders with a season, returns, reversals and unknown customers."""
    rng = np.random.default_rng(7)
    days = pd.date_range("2009-12-01", "2011-12-09")
    rows, number = [], 100_000
    for day in days:
        orders = rng.poisson(9 if day.month in (9, 10, 11) else 5)
        for _ in range(orders):
            number += 1
            # Low numbers order more often
            customer = None if rng.random() < 0.1 else int(300 * rng.random() ** 2) + 1
            country = "France" if customer and customer % 10 == 0 else UK
            stamp = day + pd.Timedelta(minutes=int(rng.integers(480, 1000)))
            sheet = SHEET_1 if day < pd.Timestamp("2010-12-01") else SHEET_2
            for code in rng.choice(40, rng.integers(1, 4), replace=False):
                line = (f"{10000 + code}", f"PRODUCT {code}")
                quantity, price = int(rng.integers(1, 20)), round(float(rng.uniform(0.5, 9)), 2)
                rows.append((sheet, str(number), *line, quantity, stamp, price, customer, country))
                if rng.random() < 0.06:
                    late = stamp + pd.Timedelta(days=int(rng.choice([0, 0, 5])), minutes=5)
                    if late < pd.Timestamp("2011-12-10"):
                        same = SHEET_1 if late < pd.Timestamp("2010-12-01") else SHEET_2
                        credit = (same, f"C{number}", *line, -quantity, late, price)
                        rows.append((*credit, customer, country))
    return make_raw(rows)


@pytest.fixture(scope="session")
def shop(shop_raw, tmp_path_factory):
    path = tmp_path_factory.mktemp("shop") / "warehouse.duckdb"
    connection = build(shop_raw, Settings(), str(path))
    yield connection
    connection.close()
