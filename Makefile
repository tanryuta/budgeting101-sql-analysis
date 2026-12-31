# Convenience targets. Everything is also runnable directly with `python -m scripts.<name>`.
PY ?= python3

.PHONY: all data db checks queries evaluate tune bench figures test slow-test app clean

all: data db checks queries evaluate

data:      ## regenerate the synthetic CSVs and ground truth (seed 42)
	$(PY) -m scripts.generate_data

db:        ## build outputs/budget.db from data/raw/*.csv
	$(PY) -m scripts.load_db --reset

checks:    ## data-quality checks (fails on error-level problems)
	$(PY) -m scripts.run_checks

queries:   ## run the analysis queries, save CSVs to outputs/results
	$(PY) -m scripts.run_queries

evaluate:  ## score every step against ground truth, write docs/EVALUATION.md
	$(PY) -m scripts.evaluate

tune:      ## choose the anomaly threshold on validation seeds
	$(PY) -m scripts.tune_anomaly_threshold

bench:     ## performance experiments, writes outputs/benchmarks.json
	$(PY) -m scripts.benchmarks

figures:   ## redraw docs/figures (needs matplotlib)
	$(PY) -m scripts.make_figures

EXPORT ?= data/app_export/sample_budgeting101_sql.csv
app:       ## load a Budgeting 101 app export (EXPORT=path/to/budgeting101_sql.csv) into outputs/app.db
	$(PY) -m scripts.load_app_export $(EXPORT)
	$(PY) -m scripts.run_checks --db outputs/app.db
	$(PY) -m scripts.run_queries --db outputs/app.db

test:      ## unit + end-to-end tests
	$(PY) -m unittest discover -s tests -t .

slow-test: ## also re-run the threshold-tuning test
	RUN_SLOW=1 $(PY) -m unittest discover -s tests -t .

clean:
	rm -rf outputs __pycache__ scripts/__pycache__ tests/__pycache__
