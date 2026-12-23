# Business requirements

What a sales team would ask of this project. The team is fictitious: the data is public and no company asked for this work.

## Users

| User | What they decide |
|---|---|
| Sales manager | Where to put sales effort, how much stock and staff to plan |
| Customer manager | Which customers to call or write to |
| Finance controller | Whether the reported total can be trusted |

## Questions

1. What drives sales, and what changed from one year to the next?
2. Which customers is the company losing?
3. What should it expect in the coming weeks?

## KPI definitions

Amounts are in pounds. "Order" means an invoice with at least one product sold.

| KPI | Definition |
|---|---|
| Gross sales | Value of product lines invoiced, at a price above zero |
| Returns | Value of product lines on cancellation invoices, shown as a positive number |
| **Net revenue** | Gross sales less returns, each on its own date |
| Return rate | Returns / gross sales |
| Orders | Number of different invoices with a product sold |
| Average order value | Gross sales / orders |
| Active customers | Customers with a number and at least one order in the period |
| New customers | Active customers whose first order in the file is in the period |
| Repeat rate | Active customers with two orders or more in the period / active customers |
| Retention | Customers of a cohort who order in a later month / customers of the cohort. A cohort is the month of the first order |

Left out of net revenue: postage, fees, bad debt, manual entries, discounts, samples, gift vouchers, tests, and orders cancelled the same day. Each amount is shown in the reconciliation.

## Rules

- Two periods are compared: year 1 (December 2009 to November 2010) and year 2 (December 2010 to November 2011). December 2011 stops on the 9th and is never compared with a full month.
- Sales without a customer number count in revenue and in orders. They are left out of every customer KPI.

## Acceptance criteria

| Need | Criteria |
|---|---|
| The total can be trusted | AT1 to AT6 |
| Comparisons are fair | AT7 |
| Customer figures are complete | AT8, AT9 |
| Predictions are tested honestly | AT10, AT11 |
| The reports show the same figures as the database | AT12, AT13, AT14 |

The criteria in full and the results are in [acceptance_tests.md](acceptance_tests.md).

## Out of scope

Margin (the file has no cost), stock, marketing spend, and any real-time refresh.
