"""Choose the anomaly threshold z on VALIDATION datasets, then report on the TEST dataset.

Picking z by staring at the dataset you report results on would be tuning on the test
set, which flatters the result. So (decision D24):
    validation seeds : 101..105   (used ONLY to pick z; five different synthetic datasets)
    test seed        : 42         (the dataset in data/raw, never used to pick z)
The best z is the one with the highest mean F1 across validation seeds; ties go to the
SMALLER z (more sensitive), since a missed spike is the costlier error for a budget alert.

Run:  python -m scripts.tune_anomaly_threshold
"""
from __future__ import annotations

import tempfile
from pathlib import Path

from scripts import common, evaluate, generate_data, load_db

Z_GRID = [2.5, 3.0, 3.5, 4.0, 4.5, 5.0]
VALIDATION_SEEDS = [101, 102, 103, 104, 105]


def f1(tp: int, fp: int, fn: int) -> float:
    return 0.0 if tp == 0 else 2 * tp / (2 * tp + fp + fn)


def score_dataset(seed: int, z_values) -> dict:
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        generate_data.generate(seed, 24, tmp / "raw", tmp / "gt.csv", tmp / "meta.json")
        db = tmp / "t.db"
        import contextlib, io
        with contextlib.redirect_stdout(io.StringIO()):
            load_db.main(["--db", str(db), "--raw", str(tmp / "raw"), "--reset"])
        con = common.connect(db)
        evaluate.load_ground_truth(con, tmp / "gt.csv")
        planted = evaluate.planted_cells(con)
        out = {}
        for z in z_values:
            flagged = evaluate.anomaly_cells(con, z)
            out[z] = (len(flagged & planted), len(flagged - planted), len(planted - flagged))
        con.close()
        return out


def main() -> dict:
    per_seed = {s: score_dataset(s, Z_GRID) for s in VALIDATION_SEEDS}
    print(f"{'z':>5} {'TP':>4} {'FP':>4} {'FN':>4} {'mean F1':>9}   (summed over validation seeds {VALIDATION_SEEDS})")
    table = {}
    for z in Z_GRID:
        tp = sum(per_seed[s][z][0] for s in VALIDATION_SEEDS)
        fp = sum(per_seed[s][z][1] for s in VALIDATION_SEEDS)
        fn = sum(per_seed[s][z][2] for s in VALIDATION_SEEDS)
        mean_f1 = sum(f1(*per_seed[s][z]) for s in VALIDATION_SEEDS) / len(VALIDATION_SEEDS)
        table[z] = {"tp": tp, "fp": fp, "fn": fn, "mean_f1": round(mean_f1, 4)}
        print(f"{z:>5} {tp:>4} {fp:>4} {fn:>4} {mean_f1:>9.3f}")
    best = max(Z_GRID, key=lambda z: (table[z]["mean_f1"], -z))
    print(f"\nBest z on validation data: {best}")
    test = score_dataset(42, [best])[best]
    print(f"Test seed 42 at z={best}: TP={test[0]} FP={test[1]} FN={test[2]}")
    return {"table": table, "best_z": best, "test": test}


if __name__ == "__main__":
    main()
