"""Charts of the documentation, one message per chart."""

from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from matplotlib.colors import LinearSegmentedColormap
from matplotlib.ticker import FuncFormatter, PercentFormatter

BLUE, ORANGE, GREY = "#257de0", "#f47230", "#9c9c9c"
INK, SOFT, GRID = "#191919", "#666666", "#e6e6e6"
BLUES = LinearSegmentedColormap.from_list("blues", ["#eaf3fe", "#84b9f3", "#257de0", "#0e3d7e"])
THOUSANDS = FuncFormatter(lambda value, _: f"£{value / 1000:,.0f}k")

plt.rcParams.update(
    {
        "font.family": "DejaVu Sans",
        "font.size": 10,
        "text.color": INK,
        "axes.labelcolor": SOFT,
        "axes.edgecolor": GRID,
        "axes.titlesize": 12.5,
        "axes.titleweight": "bold",
        "axes.titlelocation": "left",
        "axes.titlepad": 14,
        "axes.spines.top": False,
        "axes.spines.right": False,
        "axes.axisbelow": True,
        "xtick.color": SOFT,
        "ytick.color": SOFT,
        "legend.frameon": False,
        "figure.dpi": 100,
    }
)


def _save(figure: plt.Figure, path: Path) -> None:
    # Fixed metadata: the same data gives the same file.
    figure.savefig(path, dpi=130, bbox_inches="tight", metadata={"Software": None})
    plt.close(figure)


def monthly_revenue(months: pd.DataFrame, path: Path) -> None:
    """Net revenue by month, year 2 against year 1."""
    full = months[months["is_complete_month"]].sort_values("month_start")
    values = full["net_revenue"].to_numpy(dtype=float).reshape(2, 12)
    labels = [month.strftime("%b") for month in full["month_start"].iloc[:12]]
    figure, axis = plt.subplots(figsize=(8.6, 4))
    axis.plot(labels, values[0], color=GREY, linewidth=2, label="Dec 2009 to Nov 2010")
    axis.plot(labels, values[1], color=BLUE, linewidth=2, label="Dec 2010 to Nov 2011")
    axis.set_ylim(0, values.max() * 1.1)
    axis.yaxis.set_major_formatter(THOUSANDS)
    axis.yaxis.grid(color=GRID)
    axis.legend(loc="upper left")
    axis.set_title("Sales follow the same season each year, with a peak in autumn")
    axis.set_ylabel("Net revenue per month")
    _save(figure, path)


def growth(parts: pd.DataFrame, path: Path) -> None:
    """Contribution of each customer group to the change in net revenue."""
    parts = parts[parts["change"].abs() > 5000].sort_values("change")
    values = parts["change"].to_numpy(dtype=float)
    names = [
        name if count == 0 else f"{name}\n({count:,} customers)"
        for name, count in zip(parts["customer_group"], parts["customers"], strict=True)
    ]
    figure, axis = plt.subplots(figsize=(8.6, 3.4))
    bars = axis.barh(names, values, height=0.55, color=[BLUE if v > 0 else ORANGE for v in values])
    axis.bar_label(
        bars, [f"{'+' if v > 0 else '-'}£{abs(v) / 1000:,.0f}k" for v in values], padding=5
    )
    axis.axvline(0, color=SOFT, linewidth=0.8)
    axis.set_xlim(values.min() * 1.4, values.max() * 1.25)
    axis.xaxis.set_major_formatter(
        FuncFormatter(lambda v, _: f"{'-' if v < 0 else ''}£{abs(v) / 1000:,.0f}k")
    )
    axis.xaxis.grid(color=GRID)
    axis.tick_params(length=0)
    axis.spines["left"].set_visible(False)
    axis.set_title("Existing customers spent less; sales without a customer number grew")
    axis.set_xlabel("Change in net revenue, year 2 less year 1")
    _save(figure, path)


def segments(outcome: pd.DataFrame, path: Path) -> None:
    """Repurchase rate of each segment in the 90 days after it was assigned."""
    outcome = outcome.iloc[::-1]
    names = [f"{s} ({n:,})" for s, n in zip(outcome["segment"], outcome["customers"], strict=True)]
    figure, axis = plt.subplots(figsize=(8.6, 3.6))
    bars = axis.barh(names, outcome["bought_again"], height=0.6, color=BLUE)
    axis.bar_label(bars, [f"{v:.0%}" for v in outcome["bought_again"]], padding=5)
    axis.set_xlim(0, 1)
    axis.xaxis.set_major_formatter(PercentFormatter(1, decimals=0))
    axis.xaxis.grid(color=GRID)
    axis.tick_params(length=0)
    axis.set_title("The segments predict what customers do next")
    axis.set_xlabel(
        "Ordered between 10 September and 8 December 2011 (segments set on 10 September)"
    )
    _save(figure, path)


def cohorts(retention: pd.DataFrame, path: Path) -> None:
    """Share of each monthly cohort that orders again, month after month."""
    table = retention[retention["months_since_first_order"] > 0].pivot(
        index="cohort_month", columns="months_since_first_order", values="retention"
    )
    sizes = retention.drop_duplicates("cohort_month").set_index("cohort_month")["cohort_size"]
    names = [f"{month:%b %Y} ({sizes[month]})" for month in table.index]
    figure, axis = plt.subplots(figsize=(11, 7.4))
    image = axis.pcolormesh(
        np.ma.masked_invalid(table.to_numpy(dtype=float)),
        cmap=BLUES,
        vmin=0,
        vmax=0.45,
        edgecolors="white",
        linewidth=1.5,
    )
    for row, column in np.argwhere(table.notna().to_numpy()):
        value = table.iloc[row, column]
        color = "white" if value > 0.24 else INK
        axis.text(
            column + 0.5,
            row + 0.5,
            f"{value:.0%}"[:-1],
            ha="center",
            va="center",
            fontsize=8,
            color=color,
        )
    axis.set_yticks(np.arange(len(names)) + 0.5, names)
    axis.set_xticks(np.arange(table.shape[1]) + 0.5, table.columns)
    axis.invert_yaxis()
    axis.tick_params(length=0)
    axis.spines[:].set_visible(False)
    axis.set_xlabel("Months since the first order")
    axis.set_ylabel("Month of the first order (number of customers)")
    axis.set_title("After the first month, about 18% of customers order in a given month (%)")
    bar = figure.colorbar(image, ax=axis, shrink=0.5, format=PercentFormatter(1, decimals=0))
    bar.outline.set_visible(False)
    _save(figure, path)


def forecast(weeks: pd.DataFrame, path: Path) -> None:
    """Last year of actual weeks and the next eight weeks with their interval."""
    known = weeks[weeks["actual"].notna()].tail(60)
    future = weeks[weeks["forecast"].notna()]
    figure, axis = plt.subplots(figsize=(8.6, 4))
    axis.plot(known["week_start"], known["actual"], color=BLUE, linewidth=2, label="Actual")
    axis.fill_between(
        future["week_start"],
        future["low"],
        future["high"],
        color=ORANGE,
        alpha=0.2,
        linewidth=0,
        label="80% interval",
    )
    axis.plot(future["week_start"], future["forecast"], color=ORANGE, linewidth=2, label="Forecast")
    axis.set_ylim(0, None)
    axis.yaxis.set_major_formatter(THOUSANDS)
    axis.yaxis.grid(color=GRID)
    axis.legend(loc="upper left", ncols=3)
    axis.set_title("Next eight weeks: sales fall until the Christmas closure, then restart slowly")
    axis.set_ylabel("Net revenue per week")
    _save(figure, path)


def repurchase(deciles: pd.DataFrame, path: Path) -> None:
    """Predicted and observed share of buyers, by group of predicted probability."""
    figure, axis = plt.subplots(figsize=(8.6, 4))
    axis.plot(
        deciles["group"], deciles["observed"], color=BLUE, linewidth=2, marker="o", label="Observed"
    )
    axis.plot(
        deciles["group"],
        deciles["predicted"],
        color=ORANGE,
        linewidth=2,
        marker="o",
        label="Predicted",
    )
    axis.set_xticks(deciles["group"])
    axis.set_ylim(0, 1)
    axis.yaxis.set_major_formatter(PercentFormatter(1, decimals=0))
    axis.yaxis.grid(color=GRID)
    axis.legend(loc="upper right")
    axis.set_title("The ranking is right, the level is too low: the model misses the autumn peak")
    axis.set_xlabel("Test customers in ten equal groups, most likely buyers first")
    axis.set_ylabel("Ordered in the next 90 days")
    _save(figure, path)
