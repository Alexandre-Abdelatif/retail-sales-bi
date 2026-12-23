# Methodology

Figures come from the last full run; the tables are in `reports/`.

## Data

- Source: UCI "Online Retail II", CC BY 4.0. A UK online shop selling gifts, with many wholesale customers. 1,067,371 invoice lines from 1 December 2009 to 9 December 2011, in two sheets. The download is checked against a SHA-256 value.
- UCI also publishes an older file for the second year only ("Online Retail", data set 352). I compared the two once, outside the pipeline: each invoice has the same number of lines and the same amount, except one invoice with an extra postage line of £18.00 in the newer file.

## Cleaning rules

Each line gets exactly one category (`sql/02_classify.sql`). A line that no rule covers stops the run.

| Rule | Lines | Net amount | Why |
|---|---|---|---|
| Sheet overlap | 22,523 | £377,488 | The two sheets both contain 1 to 9 December 2010, line for line. Adding them without a check counts nine days twice |
| Codes that are not products | 5,812 | -£32,529 | Postage, Amazon and bank fees, bad debt, manual entries, discounts, samples, vouchers, tests |
| Price of zero | 5,973 | £0 | Stock corrections and gifts, often with notes such as "damages" |
| Cancelled the same day | 2,452 | £0 | See below |

**Orders cancelled the same day.** An order of 80,995 paper birds (£168,470) was cancelled twelve minutes later. It is a typing error, not a sale followed by a return. When a cancellation has the same customer, product, price, quantity and day as a sale, both lines are removed. Net revenue does not move. Without this rule, £377,893 would be added to both sales and returns, and the return rate would be about 3.9% instead of 2.0%. One order was cancelled by a "manual" credit instead (£38,970); a second rule covers it.

**Repeated lines are kept.** 11,741 lines are identical to another line of the same invoice. Deleting them is a common reflex. I kept them, because the shop often enters the same product several times on an invoice: this happens 20,124 times, and in half of the cases the quantities differ. Nothing shows that the equal ones are errors. Deleting them would lower net revenue by £53,452 (0.3%).

**Missing customer numbers.** 13.6% of net revenue. The sales are real, so they stay in revenue. Nothing is guessed about who bought.

**Other choices.** Codes are put in capitals and trimmed. A product keeps its most frequent description. Twelve customers have two countries: the customer table keeps the main one, the sales table the one of each invoice. Returns are dated on the day of the return, because the file does not link them to the original order.

## Star schema

`fact_sales` has one row per product line of an invoice (1,030,611 rows). Dimensions: date, product, customer, country. Customer 0 means "not identified", so every sales line finds its dimensions and no total loses rows. Amounts are exact decimals.

The KPIs are defined once, in the SQL macro `kpi()`. The dashboard, the acceptance tests and the Power BI control values all read it.

## Independent check

`checks.py` computes seven KPIs again in pandas from the raw rows, for three periods, without using the SQL. The 21 values are equal. The run fails if they are not.

## What changed between the two years

Customers are put in groups according to the years in which they ordered. The changes of the groups add up exactly to the change of net revenue (`reports/growth.csv`).

"Lost" means no order during the whole of year 2. Some of these customers may still buy without giving their number: sales without a number grew by £340k. The file cannot tell.

## Customer segments

Each customer gets a score from 1 to 5 for recency, number of orders and net revenue, by rank among all customers. Equal values get equal scores. The usual `ntile()` function does not guarantee this, and 28% of customers have exactly one order.

| Segment | Rule |
|---|---|
| Champions | Recency 4 or 5, orders + revenue scores of 8 or more |
| New | Recency 4 or 5, one order |
| Regular | Recency 4 or 5, all others |
| At risk | Recency 2 or 3, orders + revenue scores of 7 or more |
| Occasional | Recency 2 or 3, all others |
| Lost | Recency 1 |

**Do the segments mean something?** I applied the rules as of 10 September 2011 and looked at the next 90 days (`reports/segment_outcome.csv`).

![Repurchase by segment](segments.png)

**K-means.** On the same date, with the same three measures (on a log scale) and also six groups:

| | Rules | K-means |
|---|---|---|
| Share of variance explained, ordered again or not | 23.1% | 22.6% |
| Share of variance explained, amount spent (log) | 27.3% | 28.5% |

K-means does no better, and its groups must be named afterwards. The statistical criterion (silhouette) prefers two groups, which is too few to act on. I kept the rules.

**Retention.** The first cohort, December 2009, is not a real one: it holds the customers who were already there when the file starts. It is left out of averages. For the others, 18% of a cohort orders in a given later month, more in autumn.

![Cohorts](cohorts.png)

## Weekly forecast

The series is net revenue for 104 full weeks. The shop closes for a week after Christmas; these weeks count as zero.

![Net revenue by month](monthly_revenue.png)

With two years, each week of the year has been seen only once before. Methods that learn a season from several years (Holt-Winters, SARIMA) are out of reach. I compared four simple rules by forecasting eight weeks ahead from each possible week, using only the weeks before it.

| Method | Error, choice period | Error, test period | Bias, test period |
|---|---|---|---|
| **Same week last year** | 22.1% | 17.7% | -5.8% |
| Mean of the last 4 weeks | 18.8% | 22.8% | -19.2% |
| Last year x recent growth | 20.5% | 17.9% | +4.0% |
| Last year x half the recent growth | 21.3% | 17.0% | -0.9% |

Error is the sum of absolute errors divided by the sum of sales. The choice period covers 31 January to 19 June 2011 (13 starting weeks), the test period 20 June to 4 December 2011 (17 starting weeks).

A method replaces "same week last year" only if it is the best on the first period and beats it on the second. The recent mean won the first period, when sales are flat, and failed on the second, because it cannot see the autumn peak coming. So the simple rule stays. The last method did slightly better in both periods (0.7 to 0.8 points). With so few independent weeks, this gain is too small to rely on.

**Interval.** The 80% interval uses the past ratios between actual and forecast. Set on the choice period, it held 82% of the test weeks.

![Forecast](forecast.png)

**Weak point.** The rolling test does not include Christmas, because it needs 60 weeks of history. For the four weeks from 6 December 2010, "same week last year" was wrong by 26%. The coming weeks are the same season, so expect an error closer to 26% than to 18%.

**First partial check.** The week of 5 December 2011 stops on Friday at noon. It had already reached £311,450, against £296,839 forecast for the whole week and an upper limit of £409,685.

## Will a customer order again in 90 days?

- One row per customer who ordered in the last 270 days, at a given date. Six measures: days since last order, days since first order, orders, orders in the last 90 days, different products, net revenue.
- Training dates: 15 September and 14 December 2010, 14 March and 12 June 2011. Test date: 10 September 2011. Each 90-day outcome is over before the next date.
- **No leakage.** The SQL only reads lines dated before each date. AT11 deletes all later lines and checks that nothing changes.

| Test, 3,224 customers | AUC | Brier score | Bought, among the top 20% |
|---|---|---|---|
| Rule: days since last order | 0.682 | 0.243 | 77% |
| Rule: segment | 0.719 | 0.216 | 81% |
| **Logistic regression** | 0.744 | 0.230 | 91% |
| Gradient boosting | 0.745 | 0.228 | 91% |

Gradient boosting had to beat the logistic regression by 0.01 AUC on the last training date. It gained 0.005, so I kept the simpler model.

![Predicted and observed](repurchase.png)

**The order is useful, the level is not.** The model expected 41% of customers to buy and 58% did. The test period is autumn, and only one of the four training periods was. This is also why its Brier score is worse than that of the segment rule. Use the ranking to sort a list, not the percentages to plan revenue.

## Options rejected

- **Prophet, SARIMA, neural networks** for the forecast: one past season is not enough to fit or test them.
- **Customer lifetime value**: it needs margins, which the file does not have.
- **Correcting the model for the season**: with one past autumn, the correction could not be tested.

## Limits

- One shop, 2009 to 2011, no cost and no marketing data. The figures describe; they do not prove causes.
- The segments use scores relative to the other customers. A customer can change segment because the others changed.
- Customers with a single huge return can get a very low probability.
