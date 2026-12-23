-- What was known about each customer on the morning of "cutoff", over the "lookback" days before.
-- Every line read here is dated before the cut-off, so nothing from the future can leak in.
CREATE OR REPLACE MACRO customer_history(cutoff, lookback) AS TABLE (
    WITH past AS (
        SELECT * FROM fact_sales
        WHERE customer_key <> 0
          AND sale_date < cutoff
          AND sale_date >= cutoff - to_days(lookback)
    )
    SELECT
        customer_key,
        date_diff('day', max(sale_date) FILTER (WHERE line_type = 'sale'), cutoff) AS recency_days,
        date_diff('day', min(sale_date) FILTER (WHERE line_type = 'sale'), cutoff) AS tenure_days,
        count(DISTINCT invoice_no) FILTER (WHERE line_type = 'sale')               AS orders,
        count(DISTINCT invoice_no) FILTER (
            WHERE line_type = 'sale' AND sale_date >= cutoff - 90)                 AS orders_last_90_days,
        count(DISTINCT product_key) FILTER (WHERE line_type = 'sale')              AS products,
        CAST(sum(amount) AS DOUBLE)                                                AS net_revenue
    FROM past
    GROUP BY customer_key
    HAVING count(*) FILTER (WHERE line_type = 'sale') > 0
);

-- What the same customers did next: did they order in the "window" days from the cut-off, and
-- for how much.
CREATE OR REPLACE MACRO customer_outcome(cutoff, window_days) AS TABLE (
    SELECT
        customer_key,
        count(*) FILTER (WHERE line_type = 'sale') > 0 AS bought,
        CAST(sum(amount) AS DOUBLE)                    AS next_revenue
    FROM fact_sales
    WHERE customer_key <> 0
      AND sale_date >= cutoff
      AND sale_date < cutoff + to_days(window_days)
    GROUP BY customer_key
);
