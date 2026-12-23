-- RFM: recency (days since the last order), frequency (orders), monetary (net revenue).
-- A macro, so that the same rules can be applied at an earlier date and checked against what
-- customers did next. It only reads lines dated before "as_of".
-- percent_rank gives equal scores to equal values, which ntile() does not.
CREATE OR REPLACE MACRO rfm(as_of) AS TABLE (
    WITH customers AS (
        SELECT
            customer_key,
            date_diff('day', max(sale_date) FILTER (WHERE line_type = 'sale'), as_of) AS recency_days,
            count(DISTINCT invoice_no) FILTER (WHERE line_type = 'sale')              AS orders,
            sum(amount)                                                              AS net_revenue
        FROM fact_sales
        WHERE customer_key <> 0 AND sale_date < as_of
        GROUP BY customer_key
        HAVING count(*) FILTER (WHERE line_type = 'sale') > 0
    ),
    scores AS (
        SELECT
            *,
            least(5, 1 + floor(5 * percent_rank() OVER (ORDER BY recency_days DESC)))::INT AS r_score,
            least(5, 1 + floor(5 * percent_rank() OVER (ORDER BY orders)))::INT            AS f_score,
            least(5, 1 + floor(5 * percent_rank() OVER (ORDER BY net_revenue)))::INT       AS m_score
        FROM customers
    )
    SELECT
        *,
        CASE
            WHEN r_score >= 4 AND f_score + m_score >= 8 THEN 'Champions'
            WHEN r_score >= 4 AND orders = 1             THEN 'New'
            WHEN r_score >= 4                            THEN 'Regular'
            WHEN r_score >= 2 AND f_score + m_score >= 7 THEN 'At risk'
            WHEN r_score >= 2                            THEN 'Occasional'
            ELSE 'Lost'
        END AS segment
    FROM scores
);

CREATE OR REPLACE TABLE customer_rfm AS SELECT * FROM rfm(getvariable('snapshot_date'));

-- Add the segment to the customer dimension, for the dashboard and Power BI.
ALTER TABLE dim_customer ADD COLUMN segment VARCHAR;
UPDATE dim_customer SET segment = coalesce(
    (SELECT segment FROM customer_rfm WHERE customer_rfm.customer_key = dim_customer.customer_key),
    CASE WHEN customer_key = 0 THEN 'Not identified' ELSE 'Returns only' END);
