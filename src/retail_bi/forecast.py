"""Weekly revenue forecast, tested against "same week last year" with a rolling origin.

With only two years of history, each week has been seen once before. Methods that estimate a
yearly season from several cycles (Holt-Winters, SARIMA) are therefore out of reach, and the
candidates are four rules that can be written in one line.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import timedelta

import numpy as np
import pandas as pd

from retail_bi.config import Settings

SEASON = 52
BASELINE = "Same week last year"


def _same_week_last_year(history: np.ndarray, horizon: int) -> np.ndarray:
    """Values observed 52 weeks before each of the next `horizon` weeks."""
    start = len(history) - SEASON
    return history[start : start + horizon]


def _recent_growth(history: np.ndarray, weeks: int) -> float:
    """Last `weeks` weeks divided by the same weeks one year earlier."""
    recent = history[-weeks:].sum()
    year_before = history[-SEASON - weeks : -SEASON].sum()
    return float(recent / year_before)


def models(settings: Settings) -> dict[str, Callable[[np.ndarray, int], np.ndarray]]:
    """Candidate methods: each one maps the known weeks to the next `horizon` weeks."""
    weeks = settings.growth_weeks

    def adjusted(history: np.ndarray, horizon: int) -> np.ndarray:
        return _same_week_last_year(history, horizon) * _recent_growth(history, weeks)

    def average(history: np.ndarray, horizon: int) -> np.ndarray:
        return (adjusted(history, horizon) + _same_week_last_year(history, horizon)) / 2

    return {
        BASELINE: _same_week_last_year,
        "Mean of the last 4 weeks": lambda history, horizon: np.full(horizon, history[-4:].mean()),
        "Last year x recent growth": adjusted,
        "Last year x half the recent growth": average,
    }


@dataclass(frozen=True)
class Backtest:
    """Result of the rolling test, and forecast of the weeks after the data."""

    errors: pd.DataFrame  # one row per model, origin and horizon
    scores: pd.DataFrame
    by_horizon: pd.DataFrame
    best_first: str  # best model on the choice period
    chosen: str  # the same model if the test period confirms it, the baseline otherwise
    coverage: float  # share of test weeks inside the interval
    forecast: pd.DataFrame


def rolling_errors(weekly: pd.Series, settings: Settings) -> pd.DataFrame:
    """Forecast from every possible week, using only the weeks before it."""
    values = weekly.to_numpy(dtype=float)
    first = SEASON + settings.growth_weeks
    last = len(values) - settings.horizon_weeks
    if last - first < 2 * settings.horizon_weeks:
        raise ValueError("Not enough weeks for a rolling test.")
    # The choice of the model must not see any week of the final test.
    test_start = (first + last) // 2 + 2
    rows = []
    for origin in range(first, last + 1):
        history, actual = values[:origin], values[origin : origin + settings.horizon_weeks]
        if origin >= test_start:
            period = "test"
        elif origin + settings.horizon_weeks <= test_start:
            period = "choice"
        else:
            continue  # its target weeks overlap the test period
        for name, model in models(settings).items():
            predicted = model(history, settings.horizon_weeks)
            for step in range(settings.horizon_weeks):
                rows.append(
                    {
                        "period": period,
                        "model": name,
                        "origin": weekly.index[origin],
                        "week": weekly.index[origin + step],
                        "horizon": step + 1,
                        "actual": actual[step],
                        "predicted": predicted[step],
                    }
                )
    return pd.DataFrame(rows)


def score(errors: pd.DataFrame, by: list[str]) -> pd.DataFrame:
    """WAPE (total absolute error / total revenue), bias and mean absolute error."""
    gap = errors["predicted"] - errors["actual"]
    frame = errors.assign(absolute=gap.abs(), gap=gap)
    total = frame.groupby(by, sort=False).agg(
        forecasts=("actual", "size"),
        actual=("actual", "sum"),
        absolute=("absolute", "sum"),
        gap=("gap", "sum"),
    )
    return pd.DataFrame(
        {
            "forecasts": total["forecasts"],
            "wape": total["absolute"] / total["actual"],
            "bias": total["gap"] / total["actual"],
            "mae": total["absolute"] / total["forecasts"],
        }
    ).reset_index()


def _interval(errors: pd.DataFrame, level: float) -> tuple[float, float]:
    """Range of actual / predicted seen in past forecasts (closed weeks left out)."""
    open_weeks = errors[(errors["predicted"] > 0) & (errors["actual"] > 0)]
    ratio = open_weeks["actual"] / open_weeks["predicted"]
    low, high = ratio.quantile([(1 - level) / 2, (1 + level) / 2])
    return float(low), float(high)


def run_backtest(weekly: pd.Series, settings: Settings) -> Backtest:
    """Pick a model on the first period, confirm it on the second, then forecast.

    A model replaces the baseline only if it also beats it on the test period.
    """
    errors = rolling_errors(weekly, settings)
    scores = score(errors, ["period", "model"])
    wape = scores.pivot(index="model", columns="period", values="wape")
    best_first = str(wape["choice"].idxmin())
    confirmed = wape.loc[best_first, "test"] < wape.loc[BASELINE, "test"]
    chosen = best_first if confirmed else BASELINE

    of_chosen = errors[errors["model"] == chosen]
    test = of_chosen[(of_chosen["period"] == "test") & (of_chosen["actual"] > 0)]
    low, high = _interval(of_chosen[of_chosen["period"] == "choice"], settings.interval_level)
    inside = test["actual"].between(test["predicted"] * low, test["predicted"] * high)

    low, high = _interval(of_chosen, settings.interval_level)
    predicted = models(settings)[chosen](weekly.to_numpy(dtype=float), settings.horizon_weeks)
    start = weekly.index[-1]
    forecast = pd.DataFrame(
        {
            "week_start": [start + timedelta(weeks=k + 1) for k in range(settings.horizon_weeks)],
            "forecast": predicted,
            "low": predicted * low,
            "high": predicted * high,
            "same_week_last_year": _same_week_last_year(
                weekly.to_numpy(dtype=float), settings.horizon_weeks
            ),
        }
    )
    tested = errors[errors["period"] == "test"]
    by_horizon = score(tested, ["model", "horizon"])
    return Backtest(errors, scores, by_horizon, best_first, chosen, float(inside.mean()), forecast)
