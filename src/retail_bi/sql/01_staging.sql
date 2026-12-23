-- One row per source line, same order as the workbook, with clean types and codes.
-- Money is stored as an exact decimal, so totals can be compared to the penny.
CREATE OR REPLACE TABLE stg_lines AS
SELECT
    row_number() OVER (ORDER BY source_sheet, source_row)         AS line_id,
    source_sheet,
    source_row,
    invoice_no,
    invoice_no LIKE 'C%'                                          AS is_cancellation,
    invoice_ts,
    CAST(invoice_ts AS DATE)                                      AS sale_date,
    upper(trim(stock_code))                                       AS stock_code,
    nullif(regexp_replace(trim(description), '\s+', ' ', 'g'), '') AS description,
    quantity,
    CAST(unit_price AS DECIMAL(12, 3))                            AS unit_price,
    CAST(quantity * CAST(unit_price AS DECIMAL(12, 3)) AS DECIMAL(18, 3)) AS amount,
    customer_id,
    -- The first sheet ends with nine days that the second sheet also contains.
    source_sheet = getvariable('first_sheet')
        AND invoice_ts >= getvariable('overlap_start')            AS is_overlap,
    trim(country)                                                 AS country
FROM raw_lines;

-- Codes that are not products. Every other code must look like a product code (see 02).
CREATE OR REPLACE TABLE non_product_codes AS
SELECT * FROM (VALUES
    ('POST',         'shipping'),
    ('DOT',          'shipping'),
    ('C2',           'shipping'),
    ('C3',           'manual entry'),  -- one line, 4,999 units at price zero
    ('AMAZONFEE',    'fees'),
    ('BANK CHARGES', 'fees'),
    ('CRUK',         'fees'),        -- commission paid to a charity
    ('B',            'bad debt'),
    ('M',            'manual entry'),
    ('ADJUST',       'manual entry'),
    ('ADJUST2',      'manual entry'),
    ('D',            'discount'),
    ('S',            'samples'),
    ('GIFT',         'gift voucher'),
    ('TEST001',      'test'),
    ('TEST002',      'test')
) AS codes (stock_code, category);
