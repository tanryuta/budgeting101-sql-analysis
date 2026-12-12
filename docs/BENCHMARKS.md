# Benchmarks

Reproduce with `python -m scripts.benchmarks` (about one minute). Raw output is saved to `outputs/benchmarks.json` and the chart below is drawn by `python -m scripts.make_figures`.

**How to read these numbers.** Absolute times depend on the machine (these runs used SQLite 3.45.1, Python 3.12.3 and a single-core container). The **ratios and growth shapes** are what the decisions rely on, and those are stable across machines. Every experiment prints the query plan where relevant, so the claim "the index is used" is verified, not assumed.

![benchmarks](figures/05_benchmarks.png)

## 1. Floating point vs integer cents (decision D03)

200,000 synthetic transactions with a running balance. Amounts and balances are read from two-decimal strings, then the check *previous balance + amount = balance* is run with exact equality.

| Storage type | Rows failing the check | Share |
| --- | --- | --- |
| `REAL` (floating point) | 50,555 of 199,999 | **25.3%** |
| `INTEGER` cents | 0 | 0% |

Summing 200,000 amounts as floats drifts by only about 7e-10 dollars, so totals look fine. The damage shows up in exact comparisons, reconciliation and joins: perfectly good rows are reported as errors.

## 2. Indexes (decision D11)

200,000 rows. Best of 5 runs.

| Query | Plan without index | Plan with index | Without | With | Speed-up |
| --- | --- | --- | --- | --- | --- |
| One month (date range) | `SCAN transactions` | `SEARCH ... USING INDEX idx_txn_date` | 8.95 ms | 1.93 ms | **4.6x** |
| One merchant, one year | `SCAN transactions` | `SEARCH ... USING INDEX idx_txn_merchant_date` | 5.29 ms | 0.56 ms | **9.4x** |
| Monthly rollup, covering index added | `SCAN` + temp B-tree | `SCAN ... USING COVERING INDEX` | 62.1 ms | 40.7 ms | **1.5x** |

**Cost of indexing:** loading 200,000 rows into a table with three secondary indexes took 0.587 s versus 0.085 s without, a **6.9x slowdown**. Indexes are a trade, not a free improvement.

## 3. Window function vs correlated subquery (decision D18)

Running total per merchant, with the supporting index present (this *helps* the subquery, so the comparison is fair to it).

| Rows | Window function | Correlated subquery |
| --- | --- | --- |
| 4,000 | 0.0042 s | 0.0404 s |
| 8,000 | 0.0086 s | 0.1544 s |
| 16,000 | 0.0174 s | 0.6479 s |
| 32,000 | 0.0371 s | 2.8459 s |
| Growth per doubling | 2.05x, 2.02x, 2.13x | 3.82x, 4.20x, 4.39x |

A growth factor of about 2 per doubling is near-linear; about 4 is near-quadratic. The log-log slopes in the chart (about 1 versus about 2) show the same thing.

## 4. Batching writes (decision D16)

| Strategy | Rows per second |
| --- | --- |
| Commit after every row (default journal) | 3,357 |
| Commit after every row (WAL journal) | 12,718 |
| One transaction for the whole batch | 2,350,518 |

About **700x** between the slowest and fastest. The per-row modes were timed on 2,000 rows and the batch on 100,000 (rates are per second, so they are comparable). Disk behaviour varies widely between machines; the direction of the result does not.
