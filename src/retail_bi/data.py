"""Download the workbook, check it and return its rows without changing them."""

import hashlib
import logging
import shutil
import urllib.request
import zipfile
from pathlib import Path

import pandas as pd

from retail_bi.config import DATA_SHA256, DATA_URL, Settings

log = logging.getLogger(__name__)

COLUMNS = {
    "Invoice": "invoice_no",
    "StockCode": "stock_code",
    "Description": "description",
    "Quantity": "quantity",
    "InvoiceDate": "invoice_ts",
    "Price": "unit_price",
    "Customer ID": "customer_id",
    "Country": "country",
}
REQUIRED = ["invoice_no", "stock_code", "quantity", "invoice_ts", "unit_price", "country"]


class DataError(ValueError):
    """The source file is not what the project expects."""


def download(settings: Settings) -> Path:
    """Download the zip file once and compare it with the known checksum."""
    path = settings.raw_dir / "online_retail_ii.zip"
    if not path.exists():
        settings.raw_dir.mkdir(parents=True, exist_ok=True)
        log.info("Downloading %s (45 MB)", DATA_URL)
        partial = path.with_suffix(".part")
        with urllib.request.urlopen(DATA_URL, timeout=120) as reply, partial.open("wb") as file:
            shutil.copyfileobj(reply, file)
        partial.replace(path)
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    if digest != DATA_SHA256:
        raise DataError(f"{path} is not the expected file (sha256 {digest}). Delete it and retry.")
    return path


def read_workbook(path: Path) -> pd.DataFrame:
    """Read the two sheets as they are, with the sheet name and row number of each line."""
    log.info("Reading the workbook (about 25 seconds)")
    text = {"Invoice": str, "StockCode": str, "Description": str, "Country": str}
    with zipfile.ZipFile(path) as archive, archive.open("online_retail_II.xlsx") as file:
        sheets = pd.read_excel(file, sheet_name=None, engine="calamine", dtype=text)
    frames = []
    for name, sheet in sheets.items():
        missing = set(COLUMNS) - set(sheet.columns)
        if missing:
            raise DataError(f"Sheet {name}: missing columns {sorted(missing)}")
        frame = sheet[list(COLUMNS)].rename(columns=COLUMNS)
        frame.insert(0, "source_row", range(2, len(frame) + 2))
        frame.insert(0, "source_sheet", name)
        frames.append(frame)
    return pd.concat(frames, ignore_index=True)


def validate(raw: pd.DataFrame, settings: Settings) -> pd.DataFrame:
    """Stop on anything the cleaning rules do not cover, and set the column types."""
    empty = [column for column in REQUIRED if raw[column].isna().any()]
    if empty:
        raise DataError(f"Unexpected empty values in: {', '.join(empty)}")
    first, last = raw["invoice_ts"].min().date(), raw["invoice_ts"].max().date()
    if first < settings.year_1_start or last >= settings.snapshot_date:
        raise DataError(f"Dates from {first} to {last} are outside the expected period.")
    unknown = ~raw["invoice_no"].str.fullmatch(r"[AC]?\d{6}")
    if unknown.any():
        raise DataError(f"Unknown invoice format: {raw.loc[unknown, 'invoice_no'].iloc[0]}")
    if (raw["quantity"] == 0).any():
        raise DataError("Some lines have a quantity of zero.")
    typed = raw.copy()
    typed["customer_id"] = typed["customer_id"].astype("Int32")
    typed["quantity"] = typed["quantity"].astype("int32")
    return typed
