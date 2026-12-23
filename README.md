# Retail sales: KPIs, customers and forecast

[![tests](https://github.com/Alexandre-Abdelatif/retail-sales-bi/actions/workflows/tests.yml/badge.svg)](https://github.com/Alexandre-Abdelatif/retail-sales-bi/actions/workflows/tests.yml)

**Question.** An online shop wants to know what drives its sales, which customers it is losing, and what to expect in the coming weeks.

**Data.** 1,067,371 invoice lines of a real UK gift shop with many wholesale customers, December 2009 to December 2011, public UCI data set.

**What is here.** A star schema and KPIs in SQL (DuckDB), a Streamlit dashboard, customer segments, a tested weekly forecast, and the files to build the same report in Power BI.

![Dashboard, sales page](docs/dashboard_sales.png)

## Answer

Year 1 is December 2009 to November 2010, year 2 is December 2010 to November 2011.

| | Year 1 | Year 2 | Change |
|---|---|---|---|
| Net revenue | £9,188,553 | £9,312,372 | +1.3% |
| Orders | 19,692 | 18,908 | -4.0% |
| Average order value | £476 | £503 | +5.6% |
| Active customers | 4,236 | 4,292 | +1.3% |
| Repeat rate (two orders or more in the year) | 66.3% | 63.8% | -2.5 points |

**What drives sales.** Three things: the season (September to November brings 38% of the year), a few large customers (the top 1% brings 30% of identified sales), and the balance between customers won and lost. The small rise hides a weaker base: customers who ordered in both years spent £560,000 less. Among identified customers, revenue fell by 2.7%. All the growth comes from sales without a customer number.

![Where the change comes from](docs/growth.png)

**Who is leaving.** 1,531 of the 4,236 customers of year 1 (36%) did not order in year 2. They had spent £1.02 million. Today 847 good customers are "at risk": they ordered often, but their last order is 59 to 408 days old. Their spending fell from £1.72 million to £0.98 million (part of this fall comes from the definition, since the group is chosen for its silence).

**What to expect.** About £1.14 million over the next eight weeks, with the usual stop at Christmas. The forecast is simply the same week last year. It was wrong by 18% on average over the last 24 weeks, and by 26% in December 2010. The method that first looked better failed on later weeks, so I did not keep it.

## Three actions for the sales manager

1. **Call the large accounts that slowed down.** Of the 43 largest customers of year 1, 17 cut their spending by more than 30%. That is £456,000 less in one year. Others grew, but the group as a whole went from £2.31 million to £2.09 million. The list is in [reports/key_accounts.csv](reports/key_accounts.csv).
2. **Contact the 847 customers at risk, and measure the effect.** In autumn 2011, 49% of the customers then at risk ordered again within 90 days without any campaign that I know of, for £762 each. If a campaign brings back 5 more in 100 (my assumption), that is 42 customers and about £32,000 over 90 days, probably less outside autumn. Leave a random part of the list without contact, otherwise nobody will know if it worked.
3. **Ask for the customer number on every order.** Sales without one grew by 32% to £1.40 million, 15% of the total. Until then, nobody can say if "lost" customers really left.

## Can the figures be trusted?

- **The workbook total (£19,287,250.57) is explained to the penny** down to net revenue (£18,942,291.52), in eleven steps ([table](reports/reconciliation.csv)).
- **The two sheets of the source overlap.** Nine days of December 2010 are in both: 22,523 lines and £377,488 that a simple addition counts twice.
- **Two typing errors distort the returns.** Orders of £168,470 and £77,184 were cancelled within minutes. Same-day cancellations are removed on both sides; the return rate is then 2.0%, not 3.9%.
- **The KPIs are computed twice**, in SQL and separately in pandas, and match.
- The [acceptance tests](docs/acceptance_tests.md) run at each execution: 13 pass, and one cannot run without Power BI Desktop.

## Power BI

**The Power BI report is prepared, not built.** The [powerbi](powerbi/README.md) folder has the star schema export, the relationships, 16 DAX measures and the page layout. **The measures have been written but not yet run in Power BI.** Each one has a control value computed in SQL, to compare with once the report is built.

## Run it

Python 3.12.

```
python -m venv .venv
.venv\Scripts\activate          # Linux or macOS: source .venv/bin/activate
pip install -r requirements.txt
python -m retail_bi run         # downloads 45 MB, then about one minute
streamlit run app/dashboard.py
pytest
```

`run` rebuilds the database, every table in `reports/`, every chart, the Power BI files and the acceptance tests. The screenshots of the dashboard were taken by hand. The tests use invented orders and download nothing.

## How it works

| Files | Role |
|---|---|
| `data.py` | Download with a checksum, reading, validation |
| `sql/01` to `03` | Clean types, one category per line, star schema |
| `sql/04` | RFM segments (recency, frequency, monetary value) |
| `sql/05`, `06` | Reconciliation, KPI definitions, retention, comparison of the two years |
| `sql/07`, `repurchase.py` | Which customers will order again in 90 days |
| `forecast.py` | Four forecasting rules, tested week after week |
| `segmentation.py` | Segments checked on what customers did next, and compared with k-means |
| `checks.py`, `acceptance.py` | Second calculation of the KPIs, acceptance tests |
| `app/dashboard.py` | Dashboard: [sales](docs/dashboard_sales.png), [customers](docs/dashboard_customers.png), [forecast](docs/dashboard_forecast.png), [data quality](docs/dashboard_data_quality.png) |

K-means did no better than the simple segment rules, so I kept the rules. To rank customers by their chance of ordering again, a logistic regression does better than the rules (AUC 0.744 against 0.719), but its percentages are too low in autumn. The dashboard shows it to rank customers, not to plan revenue.

The needs and KPI definitions are in [docs/requirements.md](docs/requirements.md), the choices and the options I rejected in [docs/methodology.md](docs/methodology.md).

## Limits

- No cost in the file, so nothing here speaks about margin.
- Two years of data: each season has been seen once before. More history would allow better forecasts and a fair test of them.
- "New" and "lost" depend on the file. A customer from before December 2009 looks new.
- The figures describe what happened. They do not prove why.

Next steps: build the Power BI report and run its controls, add margins if a cost file exists, and load new weeks without rebuilding everything.

## Source and licence

Chen, D. (2012). *Online Retail II* [Dataset]. UCI Machine Learning Repository. https://doi.org/10.24432/C5CG6D. Licence CC BY 4.0. The code is under the MIT licence.

## Résumé en français

Ce projet analyse deux ans de ventes réelles d'une boutique en ligne britannique (données publiques UCI, un million de lignes).
Un modèle en étoile et des indicateurs en SQL alimentent un tableau de bord Streamlit ; le total est rapproché du fichier source au centime près.
Le chiffre d'affaires progresse de 1,3 %, mais les clients présents les deux années dépensent 560 000 £ de moins.
La prévision la plus simple, la même semaine un an plus tôt, a été gardée : son erreur moyenne est de 18 %.
Le rapport Power BI est préparé (données, mesures DAX, valeurs de contrôle) mais pas encore construit.
