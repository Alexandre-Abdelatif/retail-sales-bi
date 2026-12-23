-- Star schema: one fact table (a product line of an invoice) and four dimensions.

CREATE OR REPLACE TABLE dim_country AS
WITH names AS (
    SELECT DISTINCT
        country AS source_name,
        CASE country
            WHEN 'EIRE' THEN 'Ireland'
            WHEN 'RSA' THEN 'South Africa'
            WHEN 'Korea' THEN 'South Korea'
            WHEN 'Unspecified' THEN 'Not specified'
            ELSE country
        END AS country
    FROM classified_lines
    WHERE category IN ('sale', 'return')
)
SELECT
    row_number() OVER (ORDER BY country) AS country_key,
    country,
    source_name,
    CASE
        WHEN country = 'United Kingdom' THEN 'United Kingdom'
        WHEN country IN (
            'Austria', 'Belgium', 'Channel Islands', 'Cyprus', 'Czech Republic', 'Denmark',
            'European Community', 'Finland', 'France', 'Germany', 'Greece', 'Iceland', 'Ireland',
            'Italy', 'Lithuania', 'Malta', 'Netherlands', 'Norway', 'Poland', 'Portugal', 'Spain',
            'Sweden', 'Switzerland') THEN 'Rest of Europe'
        WHEN country = 'Not specified' THEN 'Not specified'
        ELSE 'Rest of the world'
    END AS region
FROM names;

-- The same product can have several descriptions: keep the most frequent one.
CREATE OR REPLACE TABLE dim_product AS
WITH ranked AS (
    SELECT stock_code, description, count(*) AS uses
    FROM classified_lines
    WHERE category IN ('sale', 'return')
    GROUP BY stock_code, description
    QUALIFY row_number() OVER (
        PARTITION BY stock_code ORDER BY description IS NULL, count(*) DESC, description) = 1
)
SELECT
    row_number() OVER (ORDER BY stock_code) AS product_key,
    stock_code,
    coalesce(description, 'No description') AS product
FROM ranked;

-- Whole calendar years, one row per day, as Power BI date tables require.
CREATE OR REPLACE TABLE dim_date AS
SELECT
    CAST(day AS DATE)                              AS date,
    year(day)                                      AS year,
    quarter(day)                                   AS quarter,
    month(day)                                     AS month_number,
    strftime(day, '%b')                            AS month_name,
    CAST(date_trunc('month', day) AS DATE)         AS month_start,
    CAST(date_trunc('week', day) AS DATE)          AS week_start,
    isodow(day)                                    AS weekday_number,
    strftime(day, '%a')                            AS weekday_name,
    CASE
        WHEN day >= getvariable('year_1_start') AND day < getvariable('year_2_start') THEN 'Year 1'
        WHEN day >= getvariable('year_2_start') AND day < getvariable('year_2_end')   THEN 'Year 2'
        ELSE 'Outside'
    END                                            AS comparison_year,
    day >= getvariable('year_1_start') AND day < getvariable('year_2_end') AS is_complete_month,
    date_trunc('week', day) BETWEEN getvariable('first_full_week')
        AND getvariable('last_full_week')          AS is_full_week
FROM generate_series(TIMESTAMP '2009-01-01', TIMESTAMP '2011-12-31', INTERVAL 1 DAY) AS days (day);

-- Customer 0 stands for lines without a customer number.
-- The country is the one with the highest sales (a few customers have two).
CREATE OR REPLACE TABLE dim_customer AS
WITH lines AS (
    SELECT * FROM classified_lines
    WHERE category IN ('sale', 'return') AND customer_id IS NOT NULL
),
main_country AS (
    SELECT customer_id, country
    FROM lines
    GROUP BY customer_id, country
    QUALIFY row_number() OVER (PARTITION BY customer_id ORDER BY sum(amount) DESC, country) = 1
),
orders AS (
    SELECT
        customer_id,
        min(sale_date) FILTER (WHERE category = 'sale') AS first_order_date,
        max(sale_date) FILTER (WHERE category = 'sale') AS last_order_date
    FROM lines
    GROUP BY customer_id
)
SELECT
    customer_id                                        AS customer_key,
    'Customer ' || customer_id                         AS customer,
    dim_country.country                                AS main_country,
    first_order_date,
    last_order_date,
    CAST(date_trunc('month', first_order_date) AS DATE) AS cohort_month
FROM orders
JOIN main_country USING (customer_id)
JOIN dim_country ON dim_country.source_name = main_country.country
UNION ALL
SELECT 0, 'Not identified', NULL, NULL, NULL, NULL;

CREATE OR REPLACE TABLE fact_sales AS
SELECT
    lines.line_id,
    lines.invoice_no,
    lines.sale_date,
    product_key,
    customer_key,
    country_key,
    lines.category                                      AS line_type,   -- 'sale' or 'return'
    lines.quantity,                                                    -- negative for returns
    lines.unit_price,
    lines.amount,                                                      -- negative for returns
    date_diff('month', cohort_month, lines.sale_date)   AS months_since_first_order,
    coalesce(lines.sale_date = first_order_date, false) AS is_first_order_day
FROM classified_lines AS lines
JOIN dim_product USING (stock_code)
JOIN dim_country ON dim_country.source_name = lines.country
JOIN dim_customer ON dim_customer.customer_key = coalesce(lines.customer_id, 0)
WHERE lines.category IN ('sale', 'return');
