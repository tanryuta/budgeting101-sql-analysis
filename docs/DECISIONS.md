# Decision log

Every non-obvious choice in this project is recorded here in the same shape:

- **Context**: the problem being solved
- **Options**: what else could have been done
- **Decision** and **Why**
- **Trade-off**: what the choice costs or where it stops working
- **Evidence**: the test, benchmark or evaluation number that backs it up
- **Concept**: the general idea behind the decision

The IDs (D01 to D27) are referenced from comments in the SQL and Python files, so you can jump from a line of code to the reasoning behind it.

> **About the "Concept" lines.** They link each decision to a general topic in data analysis or computer science (for example floating-point round-off error, asymptotic analysis, caching, or validation versus test data). The topics were chosen by checking the public UBC course descriptions for CPSC 330 (Applied Machine Learning), CPSC 320 (Algorithm Design and Analysis), CPSC 313 (Hardware and Operating Systems) and CPSC 302 (Numerical Computation). They are study-notes that connect theory to a concrete use, not claims about what any particular assignment required.

**Contents**

| Area | Decisions |
| --- | --- |
| Data representation | [D03](#d03-store-money-as-integer-cents) money as integer cents, [D04](#d04-enforce-types-with-check-constraints) enforced types, [D06](#d06-keep-the-schema-normalized-3nf) normalization, [D07](#d07-turn-foreign-keys-on-for-every-connection) foreign keys, [D09](#d09-transfers-are-not-spending) transfers |
| Cleaning pipeline | [D01](#d01-sql-lives-in-sql-files-python-only-moves-bytes) SQL in files, [D02](#d02-layered-pipeline-with-an-all-text-staging-table) layers, [D05](#d05-quarantine-bad-rows-do-not-drop-them) quarantine, [D08](#d08-duplicate-key-includes-the-running-balance) dedupe, [D10](#d10-merchant-rules-are-data-longest-pattern-wins) rules, [D14](#d14-every-step-is-idempotent) idempotency, [D16](#d16-one-transaction-per-file) transactions |
| Performance | [D11](#d11-add-indexes-only-where-measurement-justifies-them), [D12](#d12-views-define-spend-once), [D18](#d18-window-functions-instead-of-self-joins) |
| Analysis | [D13](#d13-a-zero-filled-calendar), [D17](#d17-percent-change-needs-a-rule-for-zero), [D19](#d19-never-let-the-future-leak-into-the-baseline), [D20](#d20-variance-without-sqrt-and-with-n1), [D21](#d21-detecting-recurring-charges), [D22](#d22-tolerate-one-missing-month), [D23](#d23-two-pass-baseline-to-avoid-masking), [D26](#d26-pareto-analysis-is-a-greedy-algorithm) |
| Evaluation | [D15](#d15-synthetic-seeded-data-with-ground-truth), [D24](#d24-tune-on-validation-data-report-on-test-data) |
| Scope | [D25](#d25-why-sqlite-and-what-would-change-elsewhere), [D27](#d27-load-the-budgeting-101-apps-export-through-the-same-pipeline) app export |

---

## D01. SQL lives in `.sql` files; Python only moves bytes

**Context.** The pipeline needs both file handling (read CSVs, write results) and set-based logic (validate, join, deduplicate, aggregate).
**Options.** (a) Build SQL strings inside Python. (b) Use pandas for the cleaning and SQL only for storage. (c) Keep logic in `.sql` files and let Python run them.
**Decision.** (c). Python reads CSV text into staging and executes named SQL files. Every rule about validity, matching and duplicates is in SQL.
**Why.** SQL in its own file can be read, reviewed, syntax-highlighted and run directly in any SQLite client, and `git diff` shows rule changes cleanly. It also keeps the interesting logic in one language, which is the point of a SQL project.
**Trade-off.** Reading a CSV is easier in Python than in pure SQL, so that one step stays in Python (`scripts/load_db.py`, about 20 lines). Parameters are passed as named placeholders (`:file_name`), never by string formatting, so there is no injection risk.
**Evidence.** `sql/` contains 100% of the validation, matching and analysis logic.
**Concept.** Reproducible workflows; separating data movement from transformation.

## D02. Layered pipeline with an all-text staging table

**Context.** Bank exports contain surprises: impossible dates, `N/A` in amount columns, blank descriptions.
**Options.** (a) Load straight into typed columns. (b) Clean in Python before loading. (c) Load everything as text, then validate in SQL.
**Decision.** (c): `stg_transactions` (raw text) then `transactions` (typed and validated) then views (analysis).
**Why.** If one bad value is loaded into a typed column the whole load can fail or, worse, SQLite can silently store the wrong type. Loading as text never fails, keeps the original value for debugging, and lets each failure be counted and explained.
**Trade-off.** Extra storage (the raw rows are kept) and one more step. That is cheap here and is exactly what makes row accounting possible (check `c02`).
**Evidence.** `c02_staging_accounting` proves `staged = rejected + duplicates + loaded` for every file.
**Concept.** Data cleaning as a staged, auditable process.

## D03. Store money as integer cents

**Context.** Amounts arrive as decimal strings (`-12.34`). They are added, compared and used in balance checks.
**Options.** (a) `REAL` (floating point). (b) `NUMERIC`/`DECIMAL` strings. (c) `INTEGER` whole cents.
**Decision.** (c), and parse the string **without** ever creating a float: validate the shape, delete the dot, cast to `INTEGER` (`-12.34` becomes `-1234`).
**Why.** Binary floating point cannot represent most decimal fractions exactly (`0.1 + 0.2` is not `0.3`), and the small errors accumulate when values are added. An `INTEGER` is exact. Even `CAST(x AS REAL) * 100` would introduce the error before the value is stored.
**Trade-off.** Divide by 100 for display (`/ 100.0`), and the schema supports only two-decimal currencies.
**Evidence.** On 200,000 rows, the check *previous balance + amount = balance* **fails on 25.3% of rows** (50,555 of 199,999) when values are stored as `REAL`, and on **0** rows with integer cents (`scripts/benchmarks.py money`, `tests/test_money.py`). The summed drift is tiny (about 7e-10 dollars), but exact-equality checks, reconciliation and joins break anyway.
**Concept.** Floating-point representation and round-off error accumulation (CPSC 302).

## D04. Enforce types with CHECK constraints

**Context.** SQLite uses *type affinity*: an `INTEGER` column will happily store the text `'abc'` or the real number `12.5`.
**Options.** (a) Trust the loader. (b) `STRICT` tables (SQLite 3.37+). (c) Explicit `CHECK (typeof(col) = 'integer')`.
**Decision.** (c), plus format checks on dates (`GLOB` pattern **and** `date(x) = x`) and non-zero amounts.
**Why.** The database should refuse bad data even if a future script forgets to validate it. `date(x) = x` catches impossible dates such as `2025-02-30`, because SQLite normalizes them to a different string. `STRICT` would work on newer SQLite but not on the older builds many people still have.
**Trade-off.** Slightly more verbose DDL and a small cost on insert.
**Evidence.** `tests/test_schema.py` inserts a float, a text amount, a zero amount, an impossible date and a blank description and expects each to be rejected.
**Concept.** Integrity constraints; defence in depth.

## D05. Quarantine bad rows, do not drop them

**Context.** About 1% of rows are corrupt (bad date, empty description, non-numeric amount).
**Options.** (a) Skip them silently. (b) Fail the whole load. (c) Copy them to a `rejected_rows` table with a reason code and continue.
**Decision.** (c). One view, `v_stg_parsed` (`02_parse_view.sql`), defines what valid means, and the loader, quarantine step and checks all read it.
**Why.** Silently dropping data hides problems, and failing the whole load because of one row is too fragile. A reason code turns each failure into something you can count, review and fix at the source. A single definition of "valid" means the steps cannot disagree.
**Trade-off.** Strict rules mean borderline values (`7` instead of `7.00`, `12,34`) are rejected rather than guessed. That is deliberate: guessing money is worse than asking.
**Evidence.** All 14 corrupt rows were caught (recall 100%), 0 valid rows were rejected, and all 14 got the correct reason code (`docs/EVALUATION.md` section 1).
**Concept.** Data cleaning with an audit trail.

## D06. Keep the schema normalized (3NF)

**Context.** A transaction has a merchant, and a merchant has a category.
**Options.** (a) Store the category on every transaction (convenient). (b) Store it once on the merchant and join.
**Decision.** (b). `transactions` has `merchant_id`; `merchants` has `category_id`; views flatten the join.
**Why.** The category depends on the merchant, not on the individual transaction, so storing it per transaction would copy the same fact thousands of times and let copies disagree (an update anomaly). Changing "Costco" from Groceries to Shopping is then one row, not 200.
**Trade-off.** Reads need a join, and one merchant has exactly one category, so a seller like Amazon cannot be split between categories (see Limitations).
**Evidence.** The categorization error analysis in `docs/EVALUATION.md` section 3 shows exactly where one-category-per-merchant costs accuracy (Shoppers Drug Mart rows that were really Shopping).
**Concept.** Normalization; functional dependencies.

## D07. Turn foreign keys on for every connection

**Context.** SQLite does **not** enforce foreign keys unless `PRAGMA foreign_keys = ON` is issued, and the setting is per connection.
**Decision.** All connections go through `scripts/common.connect()`, which sets the pragma. Check `c01` independently re-verifies references.
**Why.** An unenforced foreign key is only documentation. Two independent layers (constraint and check) mean a mistake in one is caught by the other.
**Evidence.** `tests/test_schema.py::test_foreign_keys_are_enforced`.
**Concept.** Referential integrity.

## D08. Duplicate key includes the running balance

**Context.** Overlapping statement exports repeat rows, but a person can also buy two identical coffees on one day, and those rows must **not** be removed.
**Options.** (a) No deduplication. (b) Key on `date + description + amount`. (c) Key on `date + description + amount + running balance`.
**Decision.** (c). Genuine repeats have different balances (the second coffee leaves less money); a re-exported row repeats the balance exactly.
**Why.** Option (b) is the common shortcut and it quietly deletes real purchases.
**Implementation notes.** The key is a readable string (not an opaque hash) so a person can see why two rows matched. The insert uses `ON CONFLICT (dedupe_key) DO NOTHING`, **not** `INSERT OR IGNORE`: `OR IGNORE` also swallows CHECK and NOT NULL violations, which would hide real bugs.
**Trade-off.** Needs a balance column in the export. If a bank does not provide one, fall back to option (b) and accept the false removals.
**Evidence.** Of 24 injected duplicates, both strategies found all 24, but the naive key also deleted **13 genuine rows** (precision 64.9%) while the balance-aware key deleted none (precision 100%, recall 100%). `docs/EVALUATION.md` section 2; `tests/test_load.py::Deduplication`.
**Concept.** Evaluating a classifier with precision and recall against a baseline (CPSC 330).

## D09. Transfers are not spending

**Context.** Paying the credit card from chequing is money moving between your own accounts. The purchases were already counted when they were made on the card.
**Options.** (a) Count every outflow. (b) Cancel the two legs of the payment against each other. (c) Give categories a `kind` (`income` / `expense` / `transfer`) and compute spending from `expense` only.
**Decision.** (c), with a signed `amount_cents` (negative = money out of that account) and `spend_cents` defined as positive for expenses and **negative for refunds**, so a refund nets against its purchase.
**Why.** Option (b) works only when both statements are loaded and post in the same month. If you import only the chequing file, option (a) double-counts every card purchase. Option (c) is correct in all those cases.
**Evidence.** `tests/test_queries.py::Money::test_a_transfer_with_only_one_leg_present_is_still_not_spending`. Mutation testing (deliberately counting transfers as spend) was caught only after I added this one-sided case: the symmetrical test could not tell the difference because the two legs cancel.
**Concept.** Avoiding double counting; defining a metric precisely before computing it.

## D10. Merchant rules are data; longest pattern wins

**Context.** Raw descriptions (`POS PURCHASE SAFEWAY #1234 VANCOUVER BC`) must map to a merchant, and then to a category.
**Options.** (a) `CASE WHEN ... LIKE` chains in the query. (b) Regex in Python. (c) A `merchant_rules` table of `LIKE` patterns.
**Decision.** (c). When several rules match, `ROW_NUMBER()` keeps the **most specific** one (longest pattern, then lowest id as a deterministic tie-break). Rows matching nothing go to an explicit `Unmapped` merchant.
**Why.** An analyst can teach the pipeline a new merchant by inserting two rows, with no code change. "Longest wins" gives a predictable, explainable precedence. `Unmapped` keeps unknown spending visible instead of losing it. Check `c05` lists the highest-value unmapped descriptions as a to-do list.
**Trade-off.** `LIKE` patterns are coarse (substring only) and the join is rows x rules, fine at this size.
**Evidence.** 87.7% of transactions (94.9% of dollars) match a rule, and 98.6% of those are categorized correctly. `tests/test_load.py::MerchantRules` covers precedence and the "one row never becomes two" case.
**Concept.** Rule-based classification; explainability.

## D11. Add indexes only where measurement justifies them

**Context.** Indexes speed up reads and slow down writes.
**Decision.** Three indexes, each tied to a named query shape: `(txn_date)` for date ranges, `(merchant_id, txn_date)` for per-merchant history, `(account_id, txn_date)` for per-account balance chains.
**Why.** `EXPLAIN QUERY PLAN` shows whether the engine scans every row or searches an index, and timings show whether it matters.
**Evidence** (200,000 rows; `scripts/benchmarks.py index`; absolute times depend on the machine, the ratios are the point):

| Query | Plan without index | Plan with index | Speed-up |
| --- | --- | --- | --- |
| One month of transactions | `SCAN transactions` | `SEARCH ... USING INDEX idx_txn_date` | 4.6x |
| One merchant, one year | `SCAN transactions` | `SEARCH ... USING INDEX idx_txn_merchant_date` | 9.4x |
| Monthly rollup | scan + temp B-tree | `SCAN ... USING COVERING INDEX` | 1.5x |

The price: inserting 200,000 rows into a table with three indexes took **6.9x longer** than into an unindexed table. That is why there are three indexes, not ten, and why bulk loading (D16) matters.
**Concept.** Asymptotic analysis: a B-tree lookup is O(log n) against an O(n) full scan (CPSC 320). A *covering* index holds every needed column so the table itself is never read, an example of locality and caching (CPSC 313).

## D12. Views define "spend" once

**Context.** Many queries need "spend per month", and a definition copied into nine files will drift.
**Decision.** `v_transactions`, `v_monthly_totals` and `v_monthly_category_dense` hold the definitions of income, spend, month and the zero-filled grid. Queries build on them.
**Trade-off.** SQLite has no materialized views, so each query recomputes from the base table. At 1,198 rows that is negligible; at millions of rows I would add a summary table refreshed after each load.
**Concept.** Single source of truth.

## D13. A zero-filled calendar

**Context.** `GROUP BY month` returns no row for a month with no spending, so `LAG()` compares *the previous row*, which may be two months ago.
**Options.** (a) Ignore it. (b) Detect gaps afterwards. (c) Build a complete month calendar with a recursive CTE and left-join onto it.
**Decision.** (c): `v_calendar_months`, then `v_monthly_category_dense` is the full month x category grid with explicit zeros.
**Why.** Month-over-month change is only meaningful between adjacent months, and "no spending" is a real value (0), not missing data.
**Evidence.** `tests/test_queries.py::CalendarAndMoM`: with spending in January and March only, March is correctly labelled *new* compared with February (0), not "-50% vs January".
**Concept.** Missing data vs zero; correctness of time-series joins.

## D14. Every step is idempotent

**Context.** Pipelines get re-run: after a fix, after adding a file, by accident.
**Decision.** Seed data uses `INSERT OR IGNORE`; each file load deletes that file's rows and reloads them inside one transaction; quarantine uses `INSERT OR REPLACE`.
**Why.** Running the pipeline twice must give the same database as running it once.
**Evidence.** `tests/test_load.py::test_reloading_a_file_is_idempotent` and `test_reference_data_load_is_idempotent`.
**Concept.** Reproducible workflows.

## D15. Synthetic, seeded data with ground truth

**Context.** Real bank statements are private, cannot be published, and come with no answer key.
**Options.** (a) Use my own statements. (b) Find a public dataset. (c) Generate realistic data with known flaws.
**Decision.** (c). `scripts/generate_data.py` (seed 42) injects duplicates, genuine repeats, corrupt rows, noisy text, unmapped merchants, price rises, a cancelled and a new subscription, and three spikes, and writes `data/ground_truth.csv` with the right answer for every row.
**Why.** With ground truth, each cleaning step can be scored like a classifier (precision, recall, accuracy) instead of eyeballed. The same seed always produces byte-identical files (tested).
**Trade-off, stated honestly.** The numbers describe *this generator*, not real banks. Real data will be messier (more date formats, decimal commas, merchants that no rule knows) and scores will be lower. `README.md` explains how to run the pipeline on your own exports.
**Evidence.** `docs/EVALUATION.md`; `tests/test_pipeline.py` regenerates the data and checks every score.
**Concept.** Evaluation against a labelled reference; reproducibility (CPSC 330).

## D16. One transaction per file

**Context.** Each commit forces SQLite to flush to disk.
**Decision.** Each file is loaded in a single transaction (`with con:`): either everything from that file is applied or nothing is.
**Evidence** (2,000 rows committed one by one vs 100,000 rows in one transaction; `scripts/benchmarks.py batching`): about 3,400 rows/s with a commit per row, about 12,700 rows/s per-row commits in WAL mode, and about 2,350,000 rows/s in a single transaction, roughly **700x**. The exact gap depends on the disk, but the direction does not.
**Why it matters beyond speed.** A transaction also gives all-or-nothing behaviour, so a crash cannot leave half a file loaded.
**Concept.** I/O cost, write batching and durability (CPSC 313).

## D17. Percent change needs a rule for zero

**Context.** `(this - last) / last` divides by zero when last month was 0.
**Decision.** Return `NULL` percent with direction `new` when last month was 0 and this month is not; `stopped` when spending falls to 0; never report `0%` or infinity for these cases.
**Why.** A misleading number is worse than a labelled gap. `NULLIF` is used the same way for savings rate and share of income.
**Evidence.** `tests/test_queries.py::CalendarAndMoM`.

## D18. Window functions instead of self-joins

**Context.** Month-over-month change, running totals and moving averages are classically written as a self-join or correlated subquery.
**Decision.** Use `LAG`, `SUM() OVER` and `AVG() OVER`: one ordered pass over the data.
**Evidence** (running total per merchant; `scripts/benchmarks.py scaling`; each doubling of the data):

| Rows | Window function | Correlated subquery |
| --- | --- | --- |
| 4,000 | 0.004 s | 0.040 s |
| 8,000 | 0.009 s | 0.154 s |
| 16,000 | 0.017 s | 0.648 s |
| 32,000 | 0.037 s | 2.846 s |
| **Time multiplier per doubling** | **about 2.0x** | **about 3.8x to 4.4x** |

Doubling the data doubles the window query's time (near-linear) but roughly quadruples the subquery's time (near-quadratic). At a million rows the difference would be hours versus seconds.
**Concept.** Empirical asymptotic analysis: O(n log n) vs O(n^2) (CPSC 320).

## D19. Never let the future leak into the baseline

**Context.** Anomaly detection and forecast evaluation both compare a month with "what was normal".
**Decision.** Every baseline is built from **earlier** months only: window frames end at `1 PRECEDING`, forecasts use `LAG` and trailing frames, and no random train/test shuffling is used.
**Why.** If a spike is allowed into its own baseline it inflates the mean and variance it is compared with and hides itself. In forecasting, a baseline that peeks at the future gives scores that cannot be reproduced in real use. This is the time-series form of keeping test data out of training.
**Evidence.** `tests/test_queries.py::Anomalies::test_a_later_spike_cannot_change_earlier_results`. Mutation test: changing the frame to include the current row makes two tests fail.
**Concept.** Data leakage; train/test separation (CPSC 330).

## D20. Variance without SQRT, and with n-1

**Context.** Flagging "more than z standard deviations above the mean" needs a standard deviation, but SQLite's `SQRT()` is not available in every build, and each baseline has only about six points.
**Decision.** Compute variance from `AVG(x*x) - AVG(x)^2` over the window, scale by `n/(n-1)` for the **sample** variance, and test `(x - mean)^2 > z^2 * variance`, which is the same test as `|x - mean| > z * sd` without a square root.
**Why.** The population formula (divide by n) systematically underestimates spread for small samples and over-flags; the sample formula corrects that.
**Concept.** Sample vs population variance; algebraic rearrangement to avoid an unavailable function.

## D21. Detecting recurring charges

**Context.** Find subscriptions and fixed monthly bills from transactions alone.
**Technique.** "Gaps and islands": mark a run start whenever a month does not follow the previous one or the amount changes too much; a running `SUM` of those marks gives every row a run id; then group by `(merchant, run id)`.
**Rules and why.**
- Only merchant-months with **exactly one** charge qualify: a coffee shop visited three times a month is a habit, not a subscription.
- Amount tolerance is **15%** of the previous month: wide enough to survive a streaming price rise (16.99 to 18.99 is +11.8%), narrow enough to reject random purchases.
- At least **4** observed months, and a run-level check that `max - min` stays within 20% of the average, because a step rule that only compares neighbours lets random amounts chain together.
**Evidence.** 10 of 10 fixed recurring charges found, plus the seasonal electricity bill; one false positive (Costco, whose random amounts happened to chain for four months): precision 91.7% (`docs/EVALUATION.md` section 5).
**Concept.** Single-pass algorithms over ordered data (O(n log n), no self-join).

## D22. Tolerate one missing month

**Context.** Early versions of the recurring query reported the gym membership, transit pass and car insurance as *cancelled and re-started*.
**Investigation.** The "gap" months were exactly the months where the charge's row had been **quarantined** as corrupt (D05). The balance reconciliation check (`c04`) showed the missing amounts to the cent.
**Decision.** A run continues across **one** missing month (`mi - prev_mi <= 2`). The output reports both `months_observed` and `span_months` so the gap is visible.
**Why.** Treating a data-loss gap as a cancellation would be a wrong conclusion drawn from a pipeline artefact. Two or more missing months still end a run.
**Evidence.** `tests/test_queries.py::test_recurring_detection` (mutation: tolerance removed, test fails).
**Concept.** Data-quality problems propagate into analysis; always ask whether a pattern is real or caused by the pipeline.

## D23. Two-pass baseline to avoid masking

**Context.** In the first version, the anomaly detector missed one of three planted spikes: a large March spike inflated the next six months' variance, so a second spike in June looked normal.
**Options.** (a) Accept it. (b) Use a robust statistic (median / MAD), but SQLite has no `MEDIAN`. (c) Two passes: flag outliers, then recompute the baseline **excluding** months flagged in the first pass.
**Decision.** (c), with one refinement pass as a deliberate stopping point.
**Evidence.** Recall rose from 2 of 3 planted spikes to 3 of 3 (`tests/test_queries.py::test_second_spike_is_not_masked_by_the_first`).
**Trade-off.** If the first pass misses a spike, the baseline stays contaminated; extra passes would help a little but add complexity.
**Concept.** Robust statistics; outliers contaminating estimates (the "masking" problem).

## D24. Tune on validation data, report on test data

**Context.** The z threshold for anomalies must be chosen. Sweeping it on the same dataset I report would make the result look better than it is.
**Decision.** `scripts/tune_anomaly_threshold.py` chooses z on five **validation** datasets (seeds 101 to 105) by mean F1; the dataset in `data/raw` (seed 42) is the **test** set and is never used to choose.

| z | True positives | False alarms | Mean F1 (5 validation datasets) |
| --- | --- | --- | --- |
| 2.5 | 15 | 20 | 0.607 |
| 3.0 | 15 | 11 | 0.761 |
| 3.5 | 15 | 7 | 0.833 |
| 4.0 | 15 | 4 | 0.893 |
| **4.5** | **15** | **2** | **0.943** |
| 5.0 | 15 | 2 | 0.943 |

Ties go to the smaller z (more sensitive), because for a budget alert a missed spike costs more than a false alarm. **Test result at z = 4.5: 3 of 3 spikes found, 0 false alarms.**
**Evidence.** `tests/test_tuning.py` (slow; run with `RUN_SLOW=1`) asserts that the value in the SQL file is the validation winner.
**Concept.** Hyperparameter selection on validation data and reporting on a held-out test set (CPSC 330).

## D25. Why SQLite, and what would change elsewhere

**Decision.** SQLite: zero setup, a single file, bundled with Python, so anyone can clone and run in a minute.
**What would change in PostgreSQL / SQL Server.** `date()` / `strftime()` become `date_trunc()` / `EXTRACT`; `GLOB` becomes a regex or `LIKE`; `STDDEV_SAMP()` and `PERCENTILE_CONT()` replace the hand-written variance and make a true median/MAD baseline possible (removing the need for D23's second pass); `INSERT ... ON CONFLICT DO NOTHING` is the same; real `NUMERIC(12,2)` types would make D03's integer-cents trick optional; `MATERIALIZED VIEW` replaces the plain views at larger scale. The window functions and CTEs port unchanged.

## D26. Pareto analysis is a greedy algorithm

**Context.** "Which merchants make up 80% of my spending?"
**Decision.** Sort merchants by spend descending and take them in order until the cumulative share reaches 80% (`q04`). The cumulative sum uses `ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW` with a deterministic `ORDER BY`; the default `RANGE` frame would give tied merchants the same running total and make the cut-off ambiguous.
**Why this is optimal.** Taking the largest first yields the **smallest** set of merchants that covers 80% (an exchange argument: replacing any chosen merchant with a smaller one can only reduce coverage).
**Evidence.** 12 merchants account for 80% of all spending; rent alone is 40.4% (`outputs/results/q04_pareto_merchants.csv`). `tests/test_queries.py::test_pareto_cumulative_share_and_cutoff`.
**Concept.** Greedy algorithms and exchange arguments (CPSC 320).

## D27. Load the Budgeting 101 app's export through the same pipeline

**Context.** The Budgeting 101 app has an **Export to SQL** button. Its CSV holds every budget item already categorized by the person, not raw bank text, and it should feed this project's checks and queries without a second, parallel pipeline.
**Options.** (a) A separate loader with its own validation. (b) Have the app write SQL `INSERT` statements. (c) Keep the bank-file format for the first four columns, add a `Category` column, and reuse the existing loader.
**Decision.** (c). `scripts/load_app_export.py` builds a fresh database (`outputs/app.db` by default), runs `sql/app_export/01_reset_reference.sql` to remove the seed accounts, merchants, keyword rules and categories, adds the app's categories and **one exact-match rule per description** (no `%` wildcards, so `Rent` cannot also match `Rental car`), then loads the rows with the unchanged `load_db.load_file`.
**Why.** Every row still goes through the strict parse view, quarantine and balance-aware dedupe, so the export is validated exactly like a bank file, and the person's categories are kept instead of being re-guessed from keywords. Option (b) would run SQL text from a file straight into the database and skip validation.
**Trade-off.** The app stores monthly amounts, so each item becomes one row on the 1st of its month: recurring-charge and price-change queries work at month level, and `q09` needs 13+ months before it returns anything. A merchant can have only one category (D06), so a description in two categories or a category with both money in and out stops the load with a message rather than being guessed (the app's export splits such names itself). A category's kind comes from the sign of its amounts.
**Evidence.** `tests/test_app_export.py` (16 tests): the app-made fixture loads with 0 rejected rows, every row keeps its app category, monthly totals match the CSV to the cent, no error-level check fails, the balance chain reconciles, every query runs, and bad inputs are refused with a reason.
**Concept.** Reusing one validated path for every input (a single source of truth), and contract tests between two systems that share a file format.

---

## Known limitations (what this project does not do)

- **Real-world date and number formats.** Only ISO dates (`YYYY-MM-DD`) and two-decimal amounts are accepted; everything else is quarantined. The Budgeting 101 app's JavaScript importer handles more formats.
- **One category per merchant** (D06). Amazon, Costco and Shoppers Drug Mart sell across categories, so a few percent of transactions are mis-categorized (see `docs/EVALUATION.md` section 3).
- **Seasonality in anomaly detection** (D23). A trailing six-month baseline cannot know that December always costs more. A same-month-last-year comparison would handle it but needs more history.
- **Recurring detection** (D21) relies on exactly one charge per month and similar amounts; weekly or annual subscriptions would need different logic.
- **Dedupe needs a balance column** (D08).
- **Synthetic data** (D15): scores will be lower on real statements.
