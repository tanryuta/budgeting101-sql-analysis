# Budgeting 101: SQL Analytics

A SQL-first data project: take messy bank and credit-card exports, **clean and validate** them, load them into a **normalized SQLite database**, and **analyze** spending with window functions, with every design decision measured, tested and written down.

It is the SQL companion to [Budgeting 101](https://github.com/tanryuta/budgeting101), a browser budgeting app. The app is where a person reviews their budget; this project is the analytics layer behind it: schema design, data cleaning, data-quality checks, and analysis queries.

> **All data in this repository is synthetic.** A seeded generator (`scripts/generate_data.py`) creates two bank exports with known, injected flaws, plus an answer key. That lets every cleaning step be *scored* like a classifier (precision, recall, accuracy) instead of eyeballed. The numbers below describe this generator, not real bank data.

![Monthly spending by category versus income](docs/figures/01_monthly_spend_vs_income.png)

## Results at a glance

Measured on the seeded dataset (seed 42). Reproduce with `make all`; every number is checked by an automated test.

| Question | Result |
| --- | --- |
| Raw rows in | 1,236 across two accounts (chequing and credit card) |
| Rows loaded / quarantined / duplicates removed | 1,198 / 14 / 24 (every row accounted for) |
| Corrupt rows caught and given the correct reason | 14 of 14, with 0 valid rows wrongly rejected |
| Duplicate removal: precision / recall | **100% / 100%** with the balance-aware key, versus **64.9% / 100%** for the common date+description+amount shortcut (it deleted 13 genuine purchases) |
| Merchant matching coverage | 87.7% of transactions, 94.9% of dollars |
| Category accuracy where matched | 98.6% of transactions |
| Planted one-off spikes found | 3 of 3, 0 false alarms (threshold chosen on separate validation data) |
| Fixed monthly charges found | 10 of 10, plus the variable electricity bill; price rises detected for rent, mobile and streaming |
| Balance reconciliation | Gaps in the running balance recover the exact net amount lost to quarantine (-620.27) |
| Best next-month spend forecast | Same month last year: MAE $491.70, versus $688.38 for "same as last month" (29% lower) |
| Integer cents vs floating point | A balance check fails on **25.3%** of rows with `REAL`, **0%** with integer cents |
| Window function vs correlated subquery | Time grows about 2x per doubling of data versus about 4x |
| Index speed-ups | 4.6x (date range), 9.4x (merchant + date); 6.9x slower inserts |

Full tables are in [docs/EVALUATION.md](docs/EVALUATION.md) and [docs/BENCHMARKS.md](docs/BENCHMARKS.md).

## Quick start

Developed and tested on Python 3.12 with SQLite 3.45. It avoids newer-Python syntax and needs SQLite 3.25+ (for window functions), but I could only run it on 3.12, so treat older Pythons as untested. No packages are needed except `matplotlib` for the charts.

```bash
git clone <this repo> && cd budgeting101-sql
make all              # build the database, run checks and queries, score everything
make test             # 81 tests
```

No `make`? Run the steps directly:

```bash
python -m scripts.load_db --reset      # CSV -> staging -> clean tables
python -m scripts.run_checks           # data-quality checks (pass / warn / info)
python -m scripts.run_queries          # analysis queries, results saved to outputs/results/
python -m scripts.evaluate             # score against ground truth
python -m unittest discover -s tests -t .
```

Open the database yourself: `sqlite3 outputs/budget.db`, then try `SELECT * FROM v_monthly_totals;`.

## How it works

```mermaid
flowchart LR
  A[CSV exports] -->|Python reads as text| B[(stg_transactions<br/>all TEXT)]
  B -->|v_stg_parsed:<br/>validate and type| C{valid?}
  C -->|no| D[(rejected_rows<br/>with reason code)]
  C -->|yes| E[merchant rules:<br/>longest pattern wins]
  E --> F{already loaded?<br/>balance-aware key}
  F -->|duplicate| G[skipped, counted]
  F -->|new| H[(transactions<br/>integer cents)]
  H --> I[views:<br/>spend, calendar, dense grid]
  I --> J[analysis queries q01 to q09]
  H --> K[data-quality checks c01 to c07]
```

| Layer | Files | What happens |
| --- | --- | --- |
| Schema | `sql/01_schema.sql` | Normalized tables, constraints, indexes |
| Validation | `sql/02_parse_view.sql` | One view defines what "valid" means; money is parsed without floating point |
| Load | `sql/load/*.sql`, `scripts/load_db.py` | Quarantine, merchant matching, deduplication; one transaction per file |
| Reference data | `sql/seed/reference_data.sql` | Accounts, categories, merchants and matching rules (data, not code) |
| Analysis views | `sql/03_views.sql` | One definition of "spend"; zero-filled month calendar |
| Analysis | `sql/queries/q01` to `q09` | Window functions, anomaly detection, recurring charges, forecast backtest |
| Checks | `sql/checks/c01` to `c07` | Orphans, row accounting, gaps, balance reconciliation, sign sanity |
| App export | `sql/app_export/*.sql`, `scripts/load_app_export.py` | Loads a CSV from the Budgeting 101 app with the app's own categories (D27) |
| Proof | `scripts/evaluate.py`, `scripts/benchmarks.py`, `tests/` | Scores against ground truth, timings, 81 tests |

## The analysis queries

| Query | Question it answers | Technique |
| --- | --- | --- |
| `q01_mom_change` | How did each category change from last month? | `LAG` over a zero-filled calendar |
| `q02_trailing_average` | What is the smoothed trend? | Moving-average window frame |
| `q03_anomalies` | Which months are unusually high? | Prior-months-only baseline, two passes, sample variance |
| `q04_pareto_merchants` | Which merchants make up 80% of spend? | Running share, greedy cut-off |
| `q05_recurring_charges` | What are my subscriptions and fixed bills? | Gaps and islands |
| `q06_price_changes` | Which fixed charges went up? | `LAG` and `LEAD` step detection |
| `q07_savings_rate` | How much am I saving? | Weighted trailing rate |
| `q08_share_of_income` | What share of income does each category take? | Join with monthly totals |
| `q09_forecast_backtest` | Which simple forecast of next month's spend is best? | Backtest with no look-ahead |

![Anomaly detection](docs/figures/02_anomalies.png)

![Forecast backtest](docs/figures/03_forecast_backtest.png)

## Why it is built this way

**[docs/DECISIONS.md](docs/DECISIONS.md)** records 27 decisions, each with context, the options considered, the trade-off, and the evidence (a test, a benchmark, or an evaluation score). A few examples:

| Decision | One-line reason | Evidence |
| --- | --- | --- |
| Money as integer cents (D03) | Floating point cannot represent most decimals exactly, and the error breaks equality checks | 25.3% of balance checks fail with `REAL`, 0% with integers |
| Balance in the duplicate key (D08) | Two identical coffees on one day are not a duplicate | Precision 64.9% to 100% |
| Quarantine, do not drop (D05) | Bad rows are evidence, not trash | 14 of 14 caught, each with a reason |
| Transfers are not spending (D09) | Paying the card would otherwise double-count every purchase | A one-sided-transfer test catches the bug |
| Zero-filled calendar (D13) | `LAG` must compare adjacent months, not "the previous row" | Test with a missing month |
| Baselines use only earlier months (D19) | A spike must not inflate its own baseline (data leakage) | Mutation-tested |
| Tune on validation, report on test (D24) | Choosing the threshold on the reported data would flatter the result | Threshold picked on 5 other datasets, then 3 of 3 on the held-out one |
| Window functions over self-joins (D18) | Linear versus quadratic growth | 2x vs 4x per doubling |

### Things that went wrong first (and what they taught)
Four mistakes were found by *measuring* and are documented because they are the most useful part:
1. **The recurring-charge detector "cancelled" subscriptions** that had really lost a month of data to quarantine (D22). Reconciliation proved the gaps were data loss.
2. **The anomaly detector missed one of three spikes** because an earlier spike inflated its baseline (D23, the masking problem).
3. **A test passed even though transfers were being counted as spending**, because the two legs of a card payment cancel out. Mutation testing exposed it, and a one-sided test now covers it (D09).
4. **The first threshold looked perfect, but it was chosen on the same data** it was scored on. It was re-chosen on separate validation datasets (D24).

## Load your budget from the Budgeting 101 app

The [Budgeting 101](https://github.com/tanryuta/budgeting101) app has an **Export to SQL** button (under every tab). It saves `budgeting101_sql.csv`, which this project loads into its own database, with the categories you chose in the app:

```bash
python -m scripts.load_app_export budgeting101_sql.csv     # builds outputs/app.db
python -m scripts.run_checks  --db outputs/app.db          # same data-quality checks
python -m scripts.run_queries --db outputs/app.db          # same queries, results in outputs/results_app/
```

Try it without the app: `make app` loads the sample export in `data/app_export/`. Each app item becomes one row on the 1st of its month, because the app stores monthly amounts rather than single purchases. How it works, what changes and what doesn't: [docs/APP_EXPORT.md](docs/APP_EXPORT.md) and decision [D27](docs/DECISIONS.md#d27-load-the-budgeting-101-apps-export-through-the-same-pipeline).

## Use your own statements

1. Put your exports in `data/raw/`, named after the account: `chequing.csv`, `credit_card.csv` (add the account in `sql/seed/reference_data.sql` if you use another name).
2. Each file needs a header row and the columns `Date, Description, Amount, Balance` in that order, with ISO dates (`2025-03-14`), two-decimal amounts, and negative numbers for money leaving the account. A balance column is needed for the duplicate rule (D08).
3. `python -m scripts.load_db --reset`, then look at `rejected_rows` (what was refused and why) and `python -m scripts.run_checks` (especially `c05_unmapped_spend`, your to-do list of merchants to add rules for).
4. Add merchants and rules to `sql/seed/reference_data.sql`; no pipeline code needs to change.

Keep real statements out of public repositories (`data/raw/` is where the synthetic samples live; add your own files to `.gitignore`).

## Repository layout

```
sql/            schema, parse view, views, seed data, load steps, queries, checks
scripts/        thin Python: generate data, load, run, evaluate, benchmark, chart
tests/          81 tests (hand-calculated fixtures, end-to-end scores, mutation-checked)
data/raw/       the synthetic bank exports (seed 42)
data/app_export/ a sample export from the Budgeting 101 app (its six example months)
data/           ground_truth.csv (the answer key) and ground_truth_meta.json
docs/           DECISIONS.md, EVALUATION.md, BENCHMARKS.md, DATA_DICTIONARY.md, APP_EXPORT.md, figures/
```

## Limitations
Synthetic data (scores will be lower on real statements), ISO dates and two-decimal amounts only, one category per merchant, no seasonal adjustment in anomaly detection, and recurring detection assumes monthly cadence. The full list, with the reasoning, is at the bottom of [docs/DECISIONS.md](docs/DECISIONS.md).
