# Loading an export from the Budgeting 101 app

The [Budgeting 101](https://github.com/tanryuta/budgeting101) app keeps a monthly budget in the browser. Its **Export to SQL** button saves every month as `budgeting101_sql.csv`, and this project loads that file so the same data-quality checks and analysis queries run on a real budget instead of the synthetic statements.

```bash
python -m scripts.load_app_export budgeting101_sql.csv     # builds outputs/app.db from scratch
python -m scripts.run_checks  --db outputs/app.db
python -m scripts.run_queries --db outputs/app.db          # results in outputs/results_app/
```

Or `make app EXPORT=path/to/budgeting101_sql.csv`. With no `EXPORT`, `make app` loads the sample in `data/app_export/`, which the app saved from its six example months.

## The file

| Column | Example | Notes |
| --- | --- | --- |
| `Date` | `2026-07-01` | The 1st of the item's month (see below) |
| `Description` | `Groceries` | The item's name in the app. `%` and `_` are replaced with spaces, because SQL `LIKE` treats them as wildcards |
| `Amount` | `-560.00` | Signed: money in is positive, money out negative. Always two decimals, no thousands separator |
| `Balance` | `1520.00` | Running balance, starting from the opening balance set on the app's Cash flow tab (0 if none) |
| `Category` | `Food` | The category chosen in the app. Income items are `Income` |

The first four columns are exactly the bank-file format in `data/raw/`, so the strict parse view, quarantine and balance-aware duplicate key apply unchanged.

## What the loader does

1. **Checks the file:** the header must be the five columns above and every row must have five fields; otherwise it stops and says which line is wrong.
2. **Works out categories:** a category whose amounts are positive is an `income` category, otherwise `expense`. A category with both, or a description that appears in two categories, stops the load, because a merchant has exactly one category here (D06). The app's export never produces either: it adds the category in brackets to a name used in two categories.
3. **Builds a fresh database** (`outputs/app.db`; it never touches `outputs/budget.db`) with the normal schema, then runs `sql/app_export/01_reset_reference.sql`. That removes the seed accounts, merchants, keyword rules and categories, which describe the synthetic bank files, and adds one account, `budgeting101_app`.
4. **Adds the app's categories and one rule per description** (`sql/app_export/02` to `04`). Each rule is the description itself with no `%`, so it matches that description and nothing longer: `Rent` does not match `Rental car`.
5. **Loads the rows** with the same `load_db.load_file` as every bank file: parse, quarantine bad rows with a reason, skip duplicates, insert.

Running it again rebuilds the database from the file, so the result is always the same (D14).

## What to expect from the results

- **Rows are monthly, not single purchases.** The app stores one amount per item per month, so each item becomes one row on the 1st. Monthly totals, savings rate (`q07`), share of income (`q08`), month-over-month change (`q01`) and anomalies (`q03`) work as usual. Recurring charges (`q05`) finds items with the same amount every month, such as rent and subscriptions.
- **`q09_forecast_backtest` needs 13 months or more**, because one of its three methods uses the same month a year earlier. With less history it returns no rows. The app's own forecast tab has a one-month-ahead backtest that works from four months.
- **`c05_unmapped_spend` should be empty**, since every row arrives with a category. A row with an empty category is kept and shown there as `Unmapped`.
- **The balance check (`c04`) should pass**, because the app writes a consistent running balance. A gap there means a row was quarantined.

## The contract between the two projects

- In this project, `tests/test_app_export.py` loads the app-made sample and checks that every row loads, keeps its category, adds up to the CSV's monthly totals to the cent, passes every error-level check and reconciles its balance, and that every query runs. It also checks that bad files are refused with a reason.
- In the app, `tests/sqlexport.test.js` checks the other side: the column order, the strict amount format, CSV quoting, wildcard removal and the splitting of names used in two categories.

If either side changes the format, one of these tests fails.
