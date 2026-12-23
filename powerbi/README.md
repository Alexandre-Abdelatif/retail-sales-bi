# Power BI report: files to build it

**Status: prepared, not built.** Power BI Desktop was not available. The DAX measures are written but have not been run in Power BI yet. The control values come from SQL.

| File | Use |
|---|---|
| `data/*.parquet` | Star schema, 11 MB, written by `python -m retail_bi run` (not in git) |
| `measures.dax` | 16 measures and 3 control queries, to paste in the DAX query view |
| `expected_values.csv` | Value of 14 measures for five filters |
| `expected_cohorts.csv` | Retention of three cohorts over six months |

## Relationships

All are one-to-many, single direction, from the dimension to the sales.

| One side | Many side |
|---|---|
| `dim_date[date]` | `fact_sales[sale_date]` |
| `dim_product[product_key]` | `fact_sales[product_key]` |
| `dim_customer[customer_key]` | `fact_sales[customer_key]` |
| `dim_country[country_key]` | `fact_sales[country_key]` |

`forecast` and `reconciliation` stay without a relationship. Mark `dim_date` as the date table. Sort `month_name` by `month_number` and `weekday_name` by `weekday_number`.

## Pages

| Page | Question | Visuals |
|---|---|---|
| 1. Sales | What drives sales? | Slicers `comparison_year` and `country`. Cards: Net revenue, Net revenue growth, Orders, Average order value, Active customers, Repeat rate, Return rate. Line: Net revenue and Net revenue previous year by `month_start`. Bars: top 10 products, top 10 countries without the United Kingdom |
| 2. Customers | Who are we losing? | Bars: Active customers and Net revenue by `segment`. Table of "At risk" customers: `customer`, `main_country`, `last_order_date`, Net revenue, `buy_again_probability` |
| 3. Retention | Do new customers come back? | Matrix: rows `cohort_month`, columns `months_since_first_order`, values Cohort retention, colour scale. Page filter `is_complete_month` = True |
| 4. Forecast | What should we expect? | Line on `forecast[week_start]`: `actual`, `forecast`, `low`, `high` |
| 5. Quality | Can we trust the total? | Table: `reconciliation[label]`, `lines`, `amount`, sorted by `step` |

## Control

Run `measures.dax` and compare with the two CSV files. Differences should be zero, apart from rounding. Then change the status of test AT14 in `src/retail_bi/acceptance.py`.
