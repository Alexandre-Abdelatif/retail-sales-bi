-- KPI definitions. docs/requirements.md gives them in words.

-- Every KPI for one selection. NULL means "no filter". date_to is excluded.
-- The dashboard, the acceptance tests and the Power BI control values all read this macro.
CREATE OR REPLACE MACRO kpi(date_from, date_to, country_name, segment_name) AS TABLE (
    WITH selection AS (
        SELECT fact_sales.*
        FROM fact_sales
        JOIN dim_country USING (country_key)
        JOIN dim_customer USING (customer_key)
        WHERE (date_from IS NULL OR sale_date >= date_from)
          AND (date_to IS NULL OR sale_date < date_to)
          AND (country_name IS NULL OR country = country_name)
          AND (segment_name IS NULL OR segment = segment_name)
    ),
    customers AS (
        SELECT
            customer_key,
            count(DISTINCT invoice_no)  AS orders,
            bool_or(is_first_order_day) AS is_new
        FROM selection
        WHERE line_type = 'sale' AND customer_key <> 0
        GROUP BY customer_key
    ),
    totals AS (
        SELECT
            coalesce(sum(amount), 0)                                             AS net_revenue,
            coalesce(sum(amount) FILTER (WHERE line_type = 'sale'), 0)           AS gross_sales,
            coalesce(-sum(amount) FILTER (WHERE line_type = 'return'), 0)        AS returns_value,
            count(DISTINCT invoice_no) FILTER (WHERE line_type = 'sale')         AS orders,
            coalesce(sum(quantity) FILTER (WHERE line_type = 'sale'), 0)         AS units_sold,
            coalesce(sum(amount) FILTER (WHERE customer_key = 0), 0)             AS unidentified_revenue
        FROM selection
    )
    SELECT
        net_revenue,
        gross_sales,
        returns_value,
        returns_value / nullif(gross_sales, 0)                        AS return_rate,
        orders,
        gross_sales / nullif(orders, 0)                               AS average_order_value,
        units_sold,
        (SELECT count(*) FROM customers)                              AS active_customers,
        (SELECT count(*) FROM customers WHERE is_new)                 AS new_customers,
        (SELECT count(*) FROM customers WHERE orders >= 2)            AS repeat_customers,
        (SELECT count(*) FROM customers WHERE orders >= 2)
            / nullif((SELECT count(*) FROM customers), 0)             AS repeat_rate,
        unidentified_revenue / nullif(net_revenue, 0)                 AS unidentified_share
    FROM totals
);

CREATE OR REPLACE VIEW v_kpi_month AS
SELECT
    month_start,
    is_complete_month,
    sum(amount)                                                       AS net_revenue,
    sum(amount) FILTER (WHERE line_type = 'sale')                     AS gross_sales,
    coalesce(-sum(amount) FILTER (WHERE line_type = 'return'), 0)     AS returns_value,
    count(DISTINCT invoice_no) FILTER (WHERE line_type = 'sale')      AS orders,
    count(DISTINCT customer_key)
        FILTER (WHERE line_type = 'sale' AND customer_key <> 0)       AS active_customers
FROM fact_sales
JOIN dim_date ON dim_date.date = fact_sales.sale_date
GROUP BY month_start, is_complete_month;

-- Weeks without any sale (Christmas closure) are kept, with zero.
CREATE OR REPLACE VIEW v_week AS
SELECT week_start, coalesce(sum(amount), 0) AS net_revenue, count(DISTINCT sale_date) AS open_days
FROM dim_date
LEFT JOIN fact_sales ON dim_date.date = fact_sales.sale_date
WHERE is_full_week
GROUP BY week_start;

-- Share of each monthly cohort that orders again N months later.
-- December 2011 is left out: only nine days are known.
CREATE OR REPLACE VIEW v_cohort_retention AS
WITH active AS (
    SELECT cohort_month, months_since_first_order, count(DISTINCT customer_key) AS customers
    FROM fact_sales
    JOIN dim_customer USING (customer_key)
    JOIN dim_date ON dim_date.date = fact_sales.sale_date
    WHERE line_type = 'sale' AND customer_key <> 0 AND is_complete_month
    GROUP BY cohort_month, months_since_first_order
)
SELECT
    cohort_month,
    months_since_first_order,
    customers,
    first_value(customers) OVER cohort             AS cohort_size,
    customers / first_value(customers) OVER cohort AS retention
FROM active
WINDOW cohort AS (PARTITION BY cohort_month ORDER BY months_since_first_order);

-- What changed between the two full years.
CREATE OR REPLACE VIEW v_year AS
SELECT
    comparison_year,
    count(DISTINCT customer_key) FILTER (WHERE line_type = 'sale' AND customer_key <> 0) AS customers,
    count(DISTINCT invoice_no) FILTER (WHERE line_type = 'sale' AND customer_key <> 0)   AS orders,
    sum(amount) FILTER (WHERE line_type = 'sale' AND customer_key <> 0)                  AS sales_identified,
    sum(amount) FILTER (WHERE line_type = 'sale' AND customer_key = 0)                   AS sales_unidentified,
    sum(amount) FILTER (WHERE line_type = 'return')                                      AS returns_value,
    sum(amount)                                                                          AS net_revenue
FROM fact_sales
JOIN dim_date ON dim_date.date = fact_sales.sale_date
WHERE comparison_year <> 'Outside'
GROUP BY comparison_year;

-- Where the change in net revenue between the two years comes from. The parts add up exactly.
CREATE OR REPLACE VIEW v_growth AS
WITH customers AS (
    SELECT
        customer_key,
        coalesce(sum(amount) FILTER (WHERE comparison_year = 'Year 1'), 0) AS year_1,
        coalesce(sum(amount) FILTER (WHERE comparison_year = 'Year 2'), 0) AS year_2,
        bool_or(line_type = 'sale' AND comparison_year = 'Year 1')         AS ordered_year_1,
        bool_or(line_type = 'sale' AND comparison_year = 'Year 2')         AS ordered_year_2
    FROM fact_sales
    JOIN dim_date ON dim_date.date = fact_sales.sale_date
    WHERE comparison_year <> 'Outside'
    GROUP BY customer_key
)
SELECT
    CASE
        WHEN customer_key = 0                     THEN 'No customer number'
        WHEN ordered_year_1 AND ordered_year_2    THEN 'Ordered in both years'
        WHEN ordered_year_1                       THEN 'Lost: no order in year 2'
        WHEN ordered_year_2                       THEN 'Won: no order in year 1'
        ELSE 'Returns only'
    END                                           AS customer_group,
    count(*) FILTER (WHERE customer_key <> 0)     AS customers,
    sum(year_1)                                   AS year_1,
    sum(year_2)                                   AS year_2,
    sum(year_2) - sum(year_1)                     AS change
FROM customers
GROUP BY ALL;

-- Weight of the largest customers among identified sales of year 2.
CREATE OR REPLACE VIEW v_concentration AS
WITH customers AS (
    SELECT customer_key, sum(amount) AS net_revenue
    FROM fact_sales
    JOIN dim_date ON dim_date.date = fact_sales.sale_date
    WHERE comparison_year = 'Year 2' AND customer_key <> 0
    GROUP BY customer_key
),
ranked AS (
    SELECT
        *,
        row_number() OVER (ORDER BY net_revenue DESC, customer_key) AS position,
        count(*) OVER ()                                           AS customers,
        sum(net_revenue) OVER ()                                   AS total
    FROM customers
)
SELECT
    share                                       AS top_share,
    count(*)                                    AS customers,
    sum(net_revenue)                            AS net_revenue,
    sum(net_revenue) / any_value(total)         AS revenue_share
FROM ranked
JOIN (VALUES (0.01), (0.05), (0.10), (0.20)) AS cuts (share) ON position <= ceil(share * customers)
GROUP BY share;

-- The largest customers of year 1 (top 1%) and what they spent the year after.
CREATE OR REPLACE VIEW v_key_accounts AS
WITH customers AS (
    SELECT
        customer_key,
        sum(amount) FILTER (WHERE comparison_year = 'Year 1')              AS year_1,
        coalesce(sum(amount) FILTER (WHERE comparison_year = 'Year 2'), 0) AS year_2
    FROM fact_sales
    JOIN dim_date ON dim_date.date = fact_sales.sale_date
    WHERE customer_key <> 0
    GROUP BY customer_key
    HAVING count(*) FILTER (WHERE comparison_year = 'Year 1' AND line_type = 'sale') > 0
)
SELECT customer, main_country, year_1, year_2, year_2 / year_1 - 1 AS change
FROM (
    SELECT
        *,
        row_number() OVER (ORDER BY year_1 DESC, customer_key) AS position,
        count(*) OVER ()                                      AS customers
    FROM customers
)
JOIN dim_customer USING (customer_key)
WHERE position <= ceil(0.01 * customers);
