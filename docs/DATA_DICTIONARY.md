# Data dictionary

All money is stored as **integer cents** (see decision D03). Dates are ISO-8601 text (`YYYY-MM-DD`), which sorts correctly as plain text.

## Tables

### `accounts`
| Column | Type | Notes |
| --- | --- | --- |
| `account_id` | INTEGER, PK | |
| `name` | TEXT, unique | Must equal the CSV file name without extension (`chequing.csv` is account `chequing`) |
| `account_type` | TEXT | `chequing` or `credit_card` |

### `categories`
| Column | Type | Notes |
| --- | --- | --- |
| `category_id` | INTEGER, PK | |
| `name` | TEXT, unique | e.g. Groceries |
| `kind` | TEXT | `income`, `expense` or `transfer`. Only `expense` counts as spending (D09) |

### `merchants`
| Column | Type | Notes |
| --- | --- | --- |
| `merchant_id` | INTEGER, PK | |
| `name` | TEXT, unique | Clean display name, e.g. `Safeway`. `Unmapped` is the fallback for unknown descriptions |
| `category_id` | INTEGER, FK | Each merchant has exactly one category (D06) |

### `merchant_rules`
| Column | Type | Notes |
| --- | --- | --- |
| `rule_id` | INTEGER, PK | Tie-break when two patterns are the same length |
| `pattern` | TEXT, unique | Upper-case SQL `LIKE` pattern, e.g. `%SAFEWAY%`. The longest matching pattern wins (D10) |
| `merchant_id` | INTEGER, FK | |

### `stg_transactions` (staging; every value is raw TEXT)
| Column | Notes |
| --- | --- |
| `stg_id`, `account_id`, `file_name`, `source_row` | `source_row` is the 1-based data row in the file; `(file_name, source_row)` is unique |
| `txn_date_raw`, `description_raw`, `amount_raw`, `balance_raw` | Exactly as read from the CSV |

### `transactions` (core fact table)
| Column | Type | Notes |
| --- | --- | --- |
| `txn_id` | INTEGER, PK | |
| `account_id` | INTEGER, FK | |
| `txn_date` | TEXT | Checked: correct shape and a real calendar date |
| `description_raw` | TEXT | Trimmed original description; never empty |
| `amount_cents` | INTEGER | **Signed**: negative = money out of this account. Never zero. Checked to be an integer |
| `balance_cents` | INTEGER, nullable | Running balance after the transaction, if the export has one |
| `merchant_id` | INTEGER, FK | Resolved by `merchant_rules`; `Unmapped` if nothing matched |
| `dedupe_key` | TEXT, unique | `account|date|lower(description)|amount|balance` (D08) |
| `source_file`, `source_row` | | Lineage back to the CSV line; `(source_file, source_row)` is unique |

### `rejected_rows` (quarantine)
| Column | Notes |
| --- | --- |
| `file_name`, `source_row` | Where the bad row came from (unique together) |
| `reason` | `bad_date`, `missing_description` or `bad_amount` |
| `*_raw` | The original values, for debugging |

### Databases built from an app export
`scripts/load_app_export.py` builds a separate database (`outputs/app.db`) with the same tables. Its reference data comes from the export instead of `sql/seed/reference_data.sql`: one account, `budgeting101_app`; the app's categories (kind `income` or `expense` from the sign of their amounts) plus `Uncategorized`; one merchant per description, each with one exact-match rule (no `%`). See [APP_EXPORT.md](APP_EXPORT.md).

## Views

| View | Purpose |
| --- | --- |
| `v_stg_parsed` | Parses and validates every staged row; defines `reject_reason`, `amount_cents`, `balance_cents`, `dedupe_key` (D05) |
| `v_transactions` | Flat, readable transactions joined to account, merchant and category, with `month`, `spend_cents` (positive for expenses, negative for refunds) and `income_cents` |
| `v_calendar_months` | Every month from the first to the last transaction, including empty months (D13) |
| `v_monthly_totals` | One row per month: income and spend |
| `v_monthly_category_dense` | One row per month **and** expense category, zero-filled |

## Indexes
| Index | Serves |
| --- | --- |
| `idx_txn_date (txn_date)` | Date-range scans and calendar bounds |
| `idx_txn_merchant_date (merchant_id, txn_date)` | Per-merchant history |
| `idx_txn_account_date (account_id, txn_date)` | Per-account balance chains |

## Entity-relationship diagram

```mermaid
erDiagram
    accounts ||--o{ transactions : has
    merchants ||--o{ transactions : "resolved to"
    categories ||--o{ merchants : classifies
    merchants ||--o{ merchant_rules : "matched by"
    accounts ||--o{ stg_transactions : "loaded from"
    transactions {
        int txn_id PK
        int account_id FK
        text txn_date
        text description_raw
        int amount_cents
        int balance_cents
        int merchant_id FK
        text dedupe_key
        text source_file
        int source_row
    }
    merchants {
        int merchant_id PK
        text name
        int category_id FK
    }
    categories {
        int category_id PK
        text name
        text kind
    }
    merchant_rules {
        int rule_id PK
        text pattern
        int merchant_id FK
    }
    accounts {
        int account_id PK
        text name
        text account_type
    }
```
