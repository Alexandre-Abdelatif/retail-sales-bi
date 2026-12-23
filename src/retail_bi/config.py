"""Every setting of the project: data source, dates, thresholds, model parameters."""

from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

DATA_URL = "https://archive.ics.uci.edu/static/public/502/online+retail+ii.zip"
DATA_SHA256 = "572e36277c2390fbfde10664750731e0a86f55e33470d91919085f0408e67bfb"


@dataclass(frozen=True)
class Settings:
    """Paths and parameters of one run."""

    root: Path = Path(__file__).resolve().parents[2]
    seed: int = 42

    # Dates. The file starts on 1 December 2009 and stops on 9 December 2011 at 12:50.
    overlap_start: date = date(2010, 12, 1)  # the first sheet repeats the second from here
    year_1_start: date = date(2009, 12, 1)  # two full years of 12 months, December to November
    year_2_start: date = date(2010, 12, 1)
    year_2_end: date = date(2011, 12, 1)  # excluded; December 2011 is a partial month
    snapshot_date: date = date(2011, 12, 10)  # customers are described as of this morning

    # Weekly forecast
    first_full_week: date = date(2009, 12, 7)
    last_full_week: date = date(2011, 11, 28)
    horizon_weeks: int = 8
    growth_weeks: int = 8  # recent weeks compared with the same weeks one year earlier
    interval_level: float = 0.80

    # Will a customer buy again?
    window_days: int = 90  # length of the period to predict
    lookback_days: int = 270  # history used, the same for every cut-off date
    test_cutoff: date = date(2011, 9, 10)

    # Segments
    kmeans_clusters: int = 6
    kmeans_repeats: int = 20

    # Assumption, not a result: extra share of "At risk" customers a campaign brings back
    reactivation_gain: float = 0.05

    def __post_init__(self) -> None:
        if not self.year_1_start < self.year_2_start < self.year_2_end:
            raise ValueError("The two comparison years must follow each other.")
        if self.first_full_week.weekday() or self.last_full_week.weekday():
            raise ValueError("Weeks start on a Monday.")
        if min(self.horizon_weeks, self.growth_weeks, self.window_days, self.lookback_days) < 1:
            raise ValueError("Durations must be at least 1.")
        if self.test_cutoff + timedelta(days=self.window_days) > self.snapshot_date:
            raise ValueError("The test period must be over before the end of the data.")

    @property
    def training_cutoffs(self) -> list[date]:
        """Four earlier cut-off dates, each one period apart, whose outcome is known in time."""
        step = timedelta(days=self.window_days)
        return [self.test_cutoff - step * k for k in (4, 3, 2, 1)]

    @property
    def raw_dir(self) -> Path:
        """Downloaded workbook (not in git)."""
        return self.root / "data" / "raw"

    @property
    def warehouse_path(self) -> Path:
        """DuckDB database (not in git)."""
        return self.root / "data" / "warehouse.duckdb"

    @property
    def reports_dir(self) -> Path:
        """Small result tables."""
        return self.root / "reports"

    @property
    def docs_dir(self) -> Path:
        """Documentation and charts."""
        return self.root / "docs"

    @property
    def powerbi_dir(self) -> Path:
        """Files used to build the Power BI report."""
        return self.root / "powerbi"
