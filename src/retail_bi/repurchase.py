"""Will a customer order again in the next 90 days?

One row per customer and cut-off date. The four training dates come before the test date, and
the outcome of each one is fully known before the next one starts.
"""

from dataclasses import dataclass
from datetime import date

import duckdb
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import brier_score_loss, roc_auc_score
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import FunctionTransformer, StandardScaler

from retail_bi.config import Settings

FEATURES = [
    "recency_days",
    "tenure_days",
    "orders",
    "orders_last_90_days",
    "products",
    "net_revenue",
]
RECENCY = "Rule: days since last order"
SEGMENT = "Rule: RFM segment"
LOGISTIC = "Logistic regression"
BOOSTING = "Gradient boosting"
MIN_AUC_GAIN = 0.01
RECENCY_LIMITS = (0, 15, 30, 60, 90, 120, 180, 10_000)  # days


@dataclass(frozen=True)
class RepurchaseResult:
    """Scores on the test date and probabilities for today's customers."""

    scores: pd.DataFrame
    chosen: str
    deciles: pd.DataFrame
    coefficients: pd.DataFrame
    test: pd.DataFrame  # test customers with their probability and outcome
    today: pd.DataFrame  # current customers with their probability


def snapshot(con: duckdb.DuckDBPyConnection, cutoff: date, settings: Settings) -> pd.DataFrame:
    """Features known at `cutoff`, and what happened in the following window."""
    frame = con.execute(
        """
        SELECT
            ?::DATE AS cutoff,
            history.*,
            rfm.segment,
            coalesce(outcome.bought, false) AS bought,
            coalesce(outcome.next_revenue, 0) AS next_revenue
        FROM customer_history(?::DATE, ?::INT) AS history
        LEFT JOIN customer_outcome(?::DATE, ?::INT) AS outcome USING (customer_key)
        JOIN rfm(?::DATE) AS rfm USING (customer_key)
        ORDER BY customer_key""",
        [cutoff, cutoff, settings.lookback_days, cutoff, settings.window_days, cutoff],
    ).df()
    frame["recency_group"] = pd.cut(frame["recency_days"], RECENCY_LIMITS)
    return frame.astype({"bought": int})


def _compress(values: np.ndarray) -> np.ndarray:
    """Logarithm that accepts zero and negative values (a customer can return more than bought)."""
    return np.sign(values) * np.log1p(np.abs(values))


def candidates(seed: int) -> dict[str, object]:
    """The two models compared with the two rules."""
    logistic = make_pipeline(
        FunctionTransformer(_compress), StandardScaler(), LogisticRegression(max_iter=1000)
    )
    boosting = HistGradientBoostingClassifier(
        max_leaf_nodes=8, learning_rate=0.05, max_iter=150, min_samples_leaf=50, random_state=seed
    )
    return {LOGISTIC: logistic, BOOSTING: boosting}


def _scores(name: str, period: str, bought: pd.Series, probability: np.ndarray) -> dict:
    order = np.argsort(-probability, kind="stable")
    top = order[: len(order) // 5]
    return {
        "period": period,
        "model": name,
        "customers": len(bought),
        "bought": float(bought.mean()),
        "auc": float(roc_auc_score(bought, probability)),
        "brier": float(brier_score_loss(bought, np.clip(probability, 0, 1))),
        "average_probability": float(probability.mean()),
        "bought_in_top_20": float(bought.to_numpy()[top].mean()),
    }


def _past_rate(train: pd.DataFrame, frame: pd.DataFrame, group: str) -> np.ndarray:
    """Rule without a model: the share of similar past customers who bought again."""
    rates = train.groupby(group, observed=True)["bought"].mean()
    return frame[group].map(rates).fillna(train["bought"].mean()).to_numpy(dtype=float)


def fit_and_predict(
    train: pd.DataFrame, frame: pd.DataFrame, seed: int
) -> tuple[dict[str, np.ndarray], pd.Series]:
    """Probabilities of `frame` for the two rules and the two models, all learned on `train`.

    Also returns the coefficients of the logistic regression.
    """
    result = {
        RECENCY: _past_rate(train, frame, "recency_group"),
        SEGMENT: _past_rate(train, frame, "segment"),
    }
    fitted = candidates(seed)
    for name, model in fitted.items():
        model.fit(train[FEATURES].to_numpy(dtype=float), train["bought"])
        result[name] = model.predict_proba(frame[FEATURES].to_numpy(dtype=float))[:, 1]
    return result, pd.Series(fitted[LOGISTIC][-1].coef_[0], index=FEATURES)


def choose(scores: pd.DataFrame) -> str:
    """Gradient boosting must beat the logistic regression by a clear margin to be preferred."""
    auc = scores.set_index("model")["auc"]
    return BOOSTING if auc[BOOSTING] - auc[LOGISTIC] >= MIN_AUC_GAIN else LOGISTIC


def run_repurchase(con: duckdb.DuckDBPyConnection, settings: Settings) -> RepurchaseResult:
    """Choose on the last training date, test once on the test date, score today's customers."""
    training = [snapshot(con, cutoff, settings) for cutoff in settings.training_cutoffs]
    test = snapshot(con, settings.test_cutoff, settings)

    earlier, last = pd.concat(training[:-1]), training[-1]
    predictions, _ = fit_and_predict(earlier, last, settings.seed)
    choice_scores = pd.DataFrame(
        [_scores(name, "choice", last["bought"], p) for name, p in predictions.items()]
    )
    chosen = choose(choice_scores)

    predictions, coefficients = fit_and_predict(pd.concat(training), test, settings.seed)
    test_scores = pd.DataFrame(
        [_scores(name, "test", test["bought"], p) for name, p in predictions.items()]
    )
    test = test.assign(probability=predictions[chosen])

    # The final model also learns from the test date, whose outcome is now known.
    today = snapshot(con, settings.snapshot_date, settings).drop(columns=["bought", "next_revenue"])
    predictions, _ = fit_and_predict(pd.concat([*training, test]), today, settings.seed)
    today = today.assign(probability=predictions[chosen])

    return RepurchaseResult(
        scores=pd.concat([choice_scores, test_scores], ignore_index=True),
        chosen=chosen,
        deciles=_deciles(test),
        coefficients=coefficients.sort_values(key=abs, ascending=False)
        .rename_axis("feature")
        .reset_index(name="coefficient"),
        test=test,
        today=today,
    )


def _deciles(test: pd.DataFrame) -> pd.DataFrame:
    """Ten equal groups of test customers, from the most to the least likely to buy."""
    rank = test["probability"].rank(method="first", ascending=False)
    return (
        test.assign(group=pd.qcut(rank, 10, labels=False) + 1)
        .groupby("group")
        .agg(
            customers=("bought", "size"),
            predicted=("probability", "mean"),
            observed=("bought", "mean"),
            next_revenue=("next_revenue", "sum"),
        )
        .reset_index()
    )
