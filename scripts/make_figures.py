"""Regenerate the charts in docs/figures from the database and outputs/benchmarks.json.

Run:  python -m scripts.make_figures      (needs matplotlib; run load_db and benchmarks first)
"""
from __future__ import annotations

import json

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

from scripts import common, evaluate

PALETTE = list(plt.cm.tab20.colors)   # 20 distinct colours: one per category, no repeats


def save(fig, name):
    common.FIGURES_DIR.mkdir(parents=True, exist_ok=True)
    fig.tight_layout()
    fig.savefig(common.FIGURES_DIR / name, dpi=130)
    plt.close(fig)
    print("wrote", name)


def rows(con, sql):
    cur = con.execute(sql)
    cols = [d[0] for d in cur.description]
    return [dict(zip(cols, r)) for r in cur.fetchall()]


def fig_overview(con):
    d = rows(con, "SELECT month, category, spend_cents/100.0 AS spend FROM v_monthly_category_dense")
    t = rows(con, "SELECT month, income_cents/100.0 AS income FROM v_monthly_totals ORDER BY month")
    months = [r["month"] for r in t]
    cats = sorted({r["category"] for r in d}, key=lambda c: -sum(r["spend"] for r in d if r["category"] == c))
    fig, ax = plt.subplots(figsize=(10, 4.6))
    bottom = [0.0] * len(months)
    for i, c in enumerate(cats):
        vals = [next(r["spend"] for r in d if r["month"] == m and r["category"] == c) for m in months]
        ax.bar(months, vals, bottom=bottom, label=c, color=PALETTE[i % len(PALETTE)], width=0.8)
        bottom = [b + v for b, v in zip(bottom, vals)]
    ax.plot(months, [r["income"] for r in t], color="black", lw=2, marker="o", ms=3, label="Income")
    ax.set_title("Monthly spending by category vs income (synthetic data)")
    ax.set_ylabel("Dollars")
    ax.set_xticks(months[::2]); ax.tick_params(axis="x", rotation=60)
    ax.legend(ncol=4, fontsize=7, frameon=False, loc="upper left")
    save(fig, "01_monthly_spend_vs_income.png")


def fig_anomalies(con):
    data = evaluate.run_query(con, "q03_anomalies")
    fig, axes = plt.subplots(1, 3, figsize=(11, 3.6), sharex=False)
    for ax, cat in zip(axes, ["Health", "Shopping", "Groceries"]):
        pts = [r for r in data if r["category"] == cat]
        ax.plot([r["month"] for r in pts], [r["spend"] for r in pts], color="#4C78A8", lw=1.5)
        hit = [r for r in pts if r["is_anomaly"]]
        ax.scatter([r["month"] for r in hit], [r["spend"] for r in hit], color="#E45756", zorder=3, label="flagged")
        ax.set_title(cat); ax.set_xticks([r["month"] for r in pts][::6]); ax.tick_params(axis="x", rotation=45, labelsize=7)
        ax.legend(frameon=False, fontsize=7)
    axes[0].set_ylabel("Dollars per month")
    fig.suptitle("Anomaly detection (q03): spend vs prior-6-month baseline, flagged months in red", fontsize=10)
    save(fig, "02_anomalies.png")


def fig_forecast(con):
    sql = """WITH m AS (SELECT month, spend_cents/100.0 AS actual FROM v_monthly_totals)
             SELECT month, actual,
                    LAG(actual,1) OVER (ORDER BY month) AS naive,
                    LAG(actual,12) OVER (ORDER BY month) AS seasonal_naive,
                    AVG(actual) OVER (ORDER BY month ROWS BETWEEN 3 PRECEDING AND 1 PRECEDING) AS trailing_3m
             FROM m ORDER BY month"""
    d = [r for r in rows(con, sql) if r["seasonal_naive"] is not None]
    fig, ax = plt.subplots(figsize=(9, 4))
    ax.plot([r["month"] for r in d], [r["actual"] for r in d], color="black", lw=2.5, label="actual")
    for key, col in (("naive", "#F58518"), ("trailing_3m", "#54A24B"), ("seasonal_naive", "#4C78A8")):
        ax.plot([r["month"] for r in d], [r[key] for r in d], color=col, lw=1.3, ls="--", label=key)
    maes = {r["method"]: r["mae_dollars"] for r in evaluate.run_query(con, "q09_forecast_backtest")}
    ax.set_title("Next-month spend: backtest of three baselines (MAE: " + ", ".join(f"{k} ${v:,.0f}" for k, v in maes.items()) + ")", fontsize=9)
    ax.set_ylabel("Dollars"); ax.tick_params(axis="x", rotation=60); ax.legend(frameon=False, fontsize=8)
    save(fig, "03_forecast_backtest.png")


def fig_pareto(con):
    d = evaluate.run_query(con, "q04_pareto_merchants")[:15]
    fig, ax = plt.subplots(figsize=(9, 4))
    ax.bar([r["merchant"] for r in d], [r["spend"] for r in d], color="#4C78A8")
    ax.tick_params(axis="x", rotation=60, labelsize=8); ax.set_ylabel("Total spend ($)")
    ax2 = ax.twinx(); ax2.plot([r["merchant"] for r in d], [r["cumulative_pct"] for r in d], color="#E45756", marker="o")
    ax2.axhline(80, color="grey", ls=":"); ax2.set_ylabel("Cumulative % of spend"); ax2.set_ylim(0, 100)
    ax.set_title("Spend concentration (q04): top 15 merchants, 80% line dotted")
    save(fig, "04_pareto.png")


def fig_benchmarks():
    path = common.OUT_DIR / "benchmarks.json"
    if not path.exists():
        print("no benchmarks.json; skipping benchmark figure"); return
    b = json.loads(path.read_text())
    fig, axes = plt.subplots(1, 3, figsize=(12, 3.8))
    sc = b["scaling"]
    axes[0].loglog(sc["sizes"], sc["window_s"], marker="o", label="window function")
    axes[0].loglog(sc["sizes"], sc["correlated_s"], marker="s", label="correlated subquery")
    axes[0].set_xlabel("rows"); axes[0].set_ylabel("seconds"); axes[0].legend(frameon=False, fontsize=8)
    axes[0].set_title("Cost vs data size (log-log)\nslope 1 ~ linear, slope 2 ~ quadratic", fontsize=9)
    names = ["date range", "merchant + date"]
    q = list(b["index"]["queries"].values())
    axes[1].bar(names + ["monthly rollup\n(covering index)"], [x["speedup_x"] for x in q] + [b["index"]["covering_index"]["speedup_x"]], color="#54A24B")
    axes[1].set_title("Query speed-up from an index (x)", fontsize=9); axes[1].tick_params(axis="x", labelsize=7)
    m = b["money"]
    axes[2].bar(["REAL (float)", "INTEGER cents"], [m["real_failure_pct"], 0], color=["#E45756", "#54A24B"])
    axes[2].set_title("Balance checks that fail (%)\nprev balance + amount = balance", fontsize=9)
    save(fig, "05_benchmarks.png")


def main():
    con = common.connect()
    fig_overview(con); fig_anomalies(con); fig_forecast(con); fig_pareto(con); fig_benchmarks()


if __name__ == "__main__":
    main()
