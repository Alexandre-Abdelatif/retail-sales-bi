from datetime import date, timedelta

import numpy as np
import pandas as pd
import pytest

from conftest import SHEET_1, UK, make_raw
from retail_bi import forecast, repurchase, segmentation
from retail_bi.warehouse import build


def weeks(values) -> pd.Series:
    return pd.Series(values, index=pd.date_range("2009-12-07", periods=len(values), freq="W-MON"))


def season(growth: float = 1.0) -> np.ndarray:
    one_year = 100 + 50 * np.sin(np.arange(52) * 2 * np.pi / 52)
    return np.concatenate([one_year, one_year * growth])


def test_baseline_is_perfect_when_the_year_repeats(settings):
    result = forecast.run_backtest(weeks(season()), settings)
    scores = result.scores.set_index(["period", "model"])["wape"]
    assert scores["test", forecast.BASELINE] == pytest.approx(0)
    assert result.chosen == forecast.BASELINE
    assert result.forecast["forecast"].to_numpy() == pytest.approx(season()[:8])


def test_steady_growth_is_found_and_confirmed(settings):
    result = forecast.run_backtest(weeks(season(1.2)), settings)
    assert result.chosen == "Last year x recent growth"
    assert result.scores.set_index(["period", "model"])["wape"]["test", result.chosen] < 1e-9


def test_a_model_that_fails_the_second_period_is_dropped(settings):
    values = season()
    values[52:80] = 170  # flat for a while: the recent mean looks best
    result = forecast.run_backtest(weeks(values), settings)
    assert result.best_first == "Mean of the last 4 weeks"
    assert result.chosen == forecast.BASELINE


def test_choice_and_test_weeks_do_not_overlap(settings):
    errors = forecast.rolling_errors(weeks(season()), settings)
    limits = errors.groupby("period")["week"].agg(["min", "max"])
    assert limits.loc["choice", "max"] < limits.loc["test", "min"]


def test_forecasts_do_not_see_the_future(settings):
    values = season(1.1)
    changed = values.copy()
    changed[90:] *= 5
    before = forecast.rolling_errors(weeks(values), settings)
    after = forecast.rolling_errors(weeks(changed), settings)
    known = before["origin"] <= weeks(values).index[90]
    pd.testing.assert_series_equal(before.loc[known, "predicted"], after.loc[known, "predicted"])


def test_scores_by_hand():
    errors = pd.DataFrame({"model": "m", "actual": [100.0, 300.0], "predicted": [120.0, 280.0]})
    row = forecast.score(errors, ["model"]).iloc[0]
    assert row["wape"] == pytest.approx(0.1)
    assert row["bias"] == pytest.approx(0)
    assert row["mae"] == pytest.approx(20)


def test_equal_customers_get_equal_scores(settings):
    raw = make_raw(
        [
            (SHEET_1, f"4{k:05d}", "10001", "MUG", 1, "2010-01-05 10:00", 2.0, k, UK)
            for k in range(1, 21)
        ]
    )
    scores = build(raw, settings).execute(
        "SELECT DISTINCT r_score, f_score, m_score, segment FROM customer_rfm"
    )
    assert len(scores.fetchall()) == 1


def test_segments_ignore_later_orders(shop, settings):
    query = "SELECT * FROM rfm(?::DATE) ORDER BY customer_key"
    before = shop.execute(query, [settings.test_cutoff]).df()
    shop.execute("BEGIN")
    shop.execute("DELETE FROM fact_sales WHERE sale_date >= ?", [settings.test_cutoff])
    after = shop.execute(query, [settings.test_cutoff]).df()
    shop.execute("ROLLBACK")
    pd.testing.assert_frame_equal(before, after)
    assert set(before["segment"]) <= set(segmentation.SEGMENT_ORDER)


def test_explained_share_by_hand():
    outcome = pd.Series([0.0, 0.0, 1.0, 1.0])
    assert segmentation.explained_share(pd.Series(list("aabb")), outcome) == pytest.approx(1)
    assert segmentation.explained_share(pd.Series(list("abab")), outcome) == pytest.approx(0)


def test_outcome_window_includes_first_day_and_excludes_last(settings):
    cutoff = date(2010, 3, 1)
    end = cutoff + timedelta(days=90)
    raw = make_raw(
        [
            (SHEET_1, f"40000{k}", "10001", "MUG", 1, "2010-02-01 10:00", 2.0, k, UK)
            for k in (1, 2, 3)
        ]
        + [
            (SHEET_1, "400011", "10001", "MUG", 1, f"{cutoff} 08:00", 2.0, 1, UK),
            (SHEET_1, "400012", "10001", "MUG", 1, f"{end - timedelta(days=1)} 18:00", 2.0, 2, UK),
            (SHEET_1, "400013", "10001", "MUG", 1, f"{end} 08:00", 2.0, 3, UK),
        ]
    )
    frame = repurchase.snapshot(build(raw, settings), cutoff, settings)
    assert frame["bought"].tolist() == [1, 1, 0]
    assert frame["recency_days"].tolist() == [28, 28, 28]
    assert frame["orders"].tolist() == [1, 1, 1]


def test_training_outcomes_end_before_the_test_date(settings):
    cutoffs = settings.training_cutoffs
    window = timedelta(days=settings.window_days)
    assert all(cutoff + window <= settings.test_cutoff for cutoff in cutoffs)
    assert cutoffs[0] - timedelta(days=settings.lookback_days) >= settings.year_1_start


def test_boosting_needs_a_clear_gain():
    def scores(gain):
        return pd.DataFrame(
            {"model": [repurchase.LOGISTIC, repurchase.BOOSTING], "auc": [0.75, 0.75 + gain]}
        )

    assert repurchase.choose(scores(0.005)) == repurchase.LOGISTIC
    assert repurchase.choose(scores(0.02)) == repurchase.BOOSTING
