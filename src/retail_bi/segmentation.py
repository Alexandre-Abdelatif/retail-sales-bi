"""Does k-means group customers better than the simple RFM rules?

Both are built with what was known on the test date, then judged on the following 90 days.
"""

import duckdb
import numpy as np
import pandas as pd
from sklearn.cluster import KMeans
from sklearn.metrics import adjusted_rand_score, silhouette_score
from sklearn.preprocessing import StandardScaler

from retail_bi.config import Settings

SEGMENT_ORDER = ["Champions", "Regular", "New", "At risk", "Occasional", "Lost"]


def past_segments(con: duckdb.DuckDBPyConnection, settings: Settings) -> pd.DataFrame:
    """RFM of every customer on the test date, with their next 90 days."""
    return con.execute(
        """
        SELECT
            rfm.* REPLACE (CAST(net_revenue AS DOUBLE) AS net_revenue),
            coalesce(bought, false)::INT AS bought,
            coalesce(next_revenue, 0)    AS next_revenue
        FROM rfm(?::DATE) AS rfm
        LEFT JOIN customer_outcome(?::DATE, ?::INT) USING (customer_key)
        ORDER BY customer_key""",
        [settings.test_cutoff, settings.test_cutoff, settings.window_days],
    ).df()


def segment_outcome(customers: pd.DataFrame) -> pd.DataFrame:
    """What each segment did in the 90 days after it was assigned."""
    table = customers.groupby("segment").agg(
        customers=("bought", "size"),
        past_revenue=("net_revenue", "sum"),
        bought_again=("bought", "mean"),
        next_revenue=("next_revenue", "sum"),
    )
    table["next_revenue_per_customer"] = table["next_revenue"] / table["customers"]
    return table.reindex(SEGMENT_ORDER).reset_index()


def explained_share(groups: pd.Series, outcome: pd.Series) -> float:
    """Share of the variance of `outcome` found between groups (0 = useless, 1 = perfect)."""
    means = outcome.groupby(groups.to_numpy()).transform("mean")
    return float(((means - outcome.mean()) ** 2).sum() / ((outcome - outcome.mean()) ** 2).sum())


def _matrix(customers: pd.DataFrame) -> np.ndarray:
    """Recency, orders and revenue on a log scale, standardised."""
    values = customers[["recency_days", "orders", "net_revenue"]].to_numpy(dtype=float)
    return StandardScaler().fit_transform(np.log1p(values.clip(min=0)))


def compare_with_kmeans(customers: pd.DataFrame, settings: Settings) -> dict[str, object]:
    """K-means with the same number of groups as the rules, and its stability."""
    matrix = _matrix(customers)
    clusters = settings.kmeans_clusters

    def fit(data: np.ndarray, count: int) -> KMeans:
        return KMeans(count, n_init=10, random_state=settings.seed).fit(data)

    reference = fit(matrix, clusters)
    labels = pd.Series(reference.labels_)
    outcomes = {"bought": customers["bought"], "log_revenue": _log_revenue(customers)}
    rng = np.random.default_rng(settings.seed)
    agreement = []
    for _ in range(settings.kmeans_repeats):
        sample = rng.integers(0, len(matrix), len(matrix))
        agreement.append(adjusted_rand_score(labels, fit(matrix[sample], clusters).predict(matrix)))
    silhouettes = {
        str(count): float(silhouette_score(matrix, fit(matrix, count).labels_))
        for count in range(2, 9)
    }
    return {
        "date": str(settings.test_cutoff),
        "customers": len(customers),
        "clusters": clusters,
        "explained_by_rules": {
            name: explained_share(customers["segment"], y) for name, y in outcomes.items()
        },
        "explained_by_kmeans": {name: explained_share(labels, y) for name, y in outcomes.items()},
        "agreement_rules_kmeans": float(adjusted_rand_score(customers["segment"], labels)),
        "kmeans_stability": float(np.mean(agreement)),
        "silhouette_by_clusters": silhouettes,
        "silhouette_of_rules": float(silhouette_score(matrix, customers["segment"])),
    }


def _log_revenue(customers: pd.DataFrame) -> pd.Series:
    """Next revenue on a log scale, so that a few very large customers do not decide alone."""
    return np.log1p(customers["next_revenue"].clip(lower=0))
