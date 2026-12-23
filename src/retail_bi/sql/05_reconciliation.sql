-- From the total of the workbook to the net revenue of the reports, one step per category.
CREATE OR REPLACE VIEW v_reconciliation AS
WITH steps AS (
    SELECT * FROM (VALUES
        (1,  'sheet overlap',     'Lines of 1-9 December 2010 present in both sheets'),
        (2,  'shipping',          'Postage and carriage charged to customers'),
        (3,  'fees',              'Amazon fees, bank charges, charity commission'),
        (4,  'bad debt',          'Bad debt adjustments'),
        (5,  'manual entry',      'Manual entries and adjustments, no product given'),
        (6,  'discount',          'Discounts, no product given'),
        (7,  'samples',           'Samples'),
        (8,  'gift voucher',      'Gift vouchers'),
        (9,  'test',              'Test products'),
        (10, 'zero price',        'Lines at price zero (stock corrections, gifts)'),
        (11, 'same-day reversal', 'Orders typed and cancelled the same day')
    ) AS t (step, category, description)
)
SELECT 0 AS step, 'Workbook total' AS label, count(*) AS lines, sum(amount) AS amount
FROM classified_lines
UNION ALL
SELECT step, 'Less: ' || steps.description, -count(line_id), coalesce(-sum(amount), 0)
FROM steps LEFT JOIN classified_lines USING (category)
GROUP BY step, steps.description
UNION ALL
SELECT 12, 'Net revenue in the reports', count(*), sum(amount)
FROM fact_sales;
