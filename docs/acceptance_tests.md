# Acceptance tests

Written by `python -m retail_bi run`, which runs these checks on the full data. The criteria come from [requirements.md](requirements.md).

The author ran them. No business user has signed them off.

| Test | Criterion | Result | Evidence |
|---|---|---|---|
| AT1 | The workbook total is explained down to net revenue, to the penny | Passed | £19,287,250.57 to £18,942,291.52; unexplained: 0 lines, £0.00 |
| AT2 | The days present in both sheets are identical and counted once | Passed | 22,523 repeated lines removed, 0 differences between the sheets |
| AT3 | Each source line has exactly one category and none is unknown | Passed | 1,067,371 lines, 0 unknown |
| AT4 | The KPIs match a second calculation in pandas, written separately from the SQL | Passed | 21 values compared over 3 periods, 0 gaps |
| AT5 | Dimension keys are unique and every sales line finds its four dimensions | Passed | 4 dimensions checked, 0 problems |
| AT6 | Totals by month, country, product and segment all give the same net revenue | Passed | £18,942,291.52 four times |
| AT7 | December 2011 is flagged as partial and left out of year-on-year comparisons | Passed | Partial: 2011-12; the two years compared have 12 full months each |
| AT8 | Each customer is in one cohort, and retention is 100% in the first month | Passed | 5,823 customers in 24 cohorts |
| AT9 | Each customer with an order has exactly one segment | Passed | 5,851 customers in 6 segments |
| AT10 | The forecast method is tested on later weeks than those used to choose it, and replaces the same week last year only if it beats it on both | Passed | Method kept: same week last year. Test weeks start on 20 June 2011; error 17.7%, baseline 17.7% |
| AT11 | The purchase prediction uses no information from after its cut-off date | Passed | 3,224 customers unchanged after deleting all later lines |
| AT12 | The Power BI files hold the same number of rows as the star schema | Passed | 5 tables, 1,030,611 sales lines |
| AT13 | Every dashboard page opens, and its net revenue is the one of the SQL views | Passed | 4 pages, 0 errors; net revenue of year 2: £9,312,372 |
| AT14 | Each DAX measure shows the control value computed in SQL | Not run | Power BI Desktop is not available here. To do by hand with `powerbi/measures.dax` |
