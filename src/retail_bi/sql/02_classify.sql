-- Each source line gets exactly one category. Only 'sale' and 'return' reach the reports;
-- the others are kept here so that the raw total can be explained line by line.

-- Orders cancelled the same day are typing errors, not returns (one of them is worth 168,470).
-- a) A cancellation with the same customer, product, price and quantity as a sale of that day.
CREATE OR REPLACE TABLE same_day_reversals AS
WITH numbered AS (
    SELECT
        line_id, invoice_ts, is_cancellation, customer_id, stock_code, unit_price, sale_date,
        abs(quantity) AS units,
        row_number() OVER (
            PARTITION BY is_cancellation, customer_id, stock_code, unit_price, sale_date, quantity
            ORDER BY invoice_ts, line_id
        ) AS occurrence
    FROM stg_lines
    WHERE customer_id IS NOT NULL
      AND unit_price > 0
      AND NOT is_overlap
      AND stock_code NOT IN (SELECT stock_code FROM non_product_codes)
)
SELECT sale.line_id AS sale_line_id, credit.line_id AS credit_line_id
FROM numbered AS sale
JOIN numbered AS credit
    USING (customer_id, stock_code, unit_price, sale_date, units, occurrence)
WHERE NOT sale.is_cancellation
  AND credit.is_cancellation
  AND sale.invoice_ts <= credit.invoice_ts;

-- b) A one-line order cancelled the same day by a "manual" credit of exactly the same amount.
INSERT INTO same_day_reversals
SELECT sale.line_id, credit.line_id
FROM stg_lines AS sale
JOIN stg_lines AS credit
  ON  credit.customer_id = sale.customer_id
  AND credit.sale_date = sale.sale_date
  AND credit.amount = -sale.amount
  AND credit.invoice_ts >= sale.invoice_ts
WHERE credit.stock_code = 'M'
  AND credit.is_cancellation
  AND sale.amount > 0
  AND sale.stock_code NOT IN (SELECT stock_code FROM non_product_codes)
  AND NOT sale.is_overlap
  AND NOT credit.is_overlap
  AND sale.line_id NOT IN (SELECT sale_line_id FROM same_day_reversals)
  AND sale.invoice_no IN (
      SELECT invoice_no FROM stg_lines WHERE NOT is_overlap GROUP BY invoice_no HAVING count(*) = 1
  )
QUALIFY row_number() OVER (PARTITION BY credit.line_id ORDER BY sale.invoice_ts DESC, sale.line_id) = 1
    AND row_number() OVER (PARTITION BY sale.line_id ORDER BY credit.invoice_ts, credit.line_id) = 1;

CREATE OR REPLACE TABLE classified_lines AS
SELECT
    lines.*,
    CASE
        WHEN is_overlap                                         THEN 'sheet overlap'
        WHEN line_id IN (SELECT sale_line_id FROM same_day_reversals)
             OR line_id IN (SELECT credit_line_id FROM same_day_reversals)
                                                                THEN 'same-day reversal'
        WHEN codes.category IS NOT NULL                         THEN codes.category
        WHEN stock_code LIKE 'GIFT\_%' ESCAPE '\'               THEN 'gift voucher'
        WHEN NOT regexp_full_match(stock_code, '[0-9]{5}[A-Z]*|DCGS[0-9A-Z]+|PADS|SP1002')
                                                                THEN 'unknown code'
        WHEN unit_price = 0                                     THEN 'zero price'
        WHEN unit_price > 0 AND is_cancellation AND quantity < 0     THEN 'return'
        WHEN unit_price > 0 AND NOT is_cancellation AND quantity > 0 THEN 'sale'
        ELSE 'unknown sign'
    END AS category
FROM stg_lines AS lines
LEFT JOIN non_product_codes AS codes USING (stock_code);
