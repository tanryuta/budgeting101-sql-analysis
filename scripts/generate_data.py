"""Generate a reproducible, SYNTHETIC two-account bank export with known flaws.

Why synthetic? (decision D15) Real statements are sensitive and cannot be
published, and with real data nobody knows the right answer. Here the generator
writes a second file, data/ground_truth.csv, recording the truth for every row
(true merchant, true category, which rows are injected duplicates, which are
corrupt, which are planted spikes). scripts/evaluate.py then scores each
cleaning step against that truth, with precision and recall, the way a model
would be evaluated.

Injected problems (all seeded, so every run produces identical files):
  * re-export duplicates : identical rows (same balance) from overlapping exports
  * legit repeats        : identical same-day purchases that are NOT duplicates
  * corrupt rows         : impossible dates, empty descriptions, non-numeric amounts
  * messy text           : case changes, store numbers, stray spaces
  * unmapped merchants   : shops that no matching rule knows about
  * planted events       : three one-off spikes, price rises, a cancelled and a new subscription

Run:  python -m scripts.generate_data [--seed 42] [--months 24]
"""
from __future__ import annotations

import argparse
import csv
import json
import random
from dataclasses import dataclass, field
from datetime import date, timedelta

from scripts.common import GROUND_TRUTH, META_PATH, RAW_DIR

START_YEAR, START_MONTH = 2025, 1

# Fixed-amount recurring charges the detector should find (ground truth for
# q05_recurring_charges). Hydro is a real monthly bill but its amount swings with
# the season, so it is listed separately: finding it is a bonus, not an expectation.
FIXED_RECURRING = [
    "Landlord Rent", "Rogers", "Telus Internet", "GoodLife Fitness", "ICBC Insurance",
    "Netflix", "Spotify", "Apple iCloud", "Disney Plus", "Compass Transit",
]

VARIABLE_RECURRING = ["BC Hydro"]

# One-off spikes planted in the data: (date, true merchant, description,
# true category, amount in dollars)
ANOMALY_EVENTS = [
    (date(2025, 8, 12), "West End Dental", "WEST END DENTAL CENTRE", "Health", 640.00),
    (date(2026, 3, 14), "Best Buy", "BEST BUY #512 VANCOUVER BC", "Shopping", 1899.00),
    # The merchant rule maps Canadian Tire to Shopping, but this is a car repair
    # (Transport): a deliberate, realistic categorisation error.
    (date(2026, 6, 8), "Canadian Tire", "CANADIAN TIRE AUTO SERVICE #305", "Transport", 1150.37),
]

# Shops that NO matching rule knows about: (name, true category)
UNMAPPED_SHOPS = [
    ("JOES CORNER STORE", "Groceries"), ("LUCKY NOODLE HOUSE", "Dining"),
    ("MAPLE LEAF HARDWARE", "Shopping"), ("GREEN LEAF YOGA", "Health"),
    ("KITSILANO BIKE SHOP", "Transport"), ("BOOKWORM BOOKS", "Shopping"),
    ("PETLAND", "Shopping"), ("CORNERSTONE PHARMACY", "Health"),
]


@dataclass
class Txn:
    acct: str
    d: date
    desc: str
    cents: int                    # signed: negative = money out of this account
    merchant: str
    category: str                 # TRUE category (may differ from the rule's)
    tags: set = field(default_factory=set)
    seq: int = 0


def cents(dollars: float) -> int:
    return int(round(dollars * 100))


def fmt_money(c: int) -> str:
    sign = "-" if c < 0 else ""
    return f"{sign}{abs(c) // 100}.{abs(c) % 100:02d}"


def month_list(n: int):
    return [(START_YEAR + (START_MONTH - 1 + i) // 12, (START_MONTH - 1 + i) % 12 + 1) for i in range(n)]


def days_in(y: int, m: int) -> int:
    nxt = date(y + (m == 12), m % 12 + 1, 1)
    return (nxt - date(y, m, 1)).days


class Builder:
    def __init__(self, seed: int, months: int):
        self.rng = random.Random(seed)
        self.months = month_list(months)
        self.txns: list[Txn] = []
        self.seq = 0

    # ------------------------------------------------------------ helpers
    def add(self, acct, d, merchant, category, desc, amount_cents, tags=()):
        self.seq += 1
        self.txns.append(Txn(acct, d, self.style(desc), amount_cents, merchant, category, set(tags), self.seq))

    def style(self, desc: str) -> str:
        """Make descriptions look like real bank text: prefixes, case, spacing."""
        r = self.rng.random()
        if r < 0.10:
            return "POS PURCHASE " + desc
        if r < 0.18:
            return desc.lower()
        if r < 0.22:
            return desc.title()
        return desc

    def day(self, y, m, lo=1, hi=28):
        return date(y, m, self.rng.randint(lo, min(hi, days_in(y, m))))

    # ------------------------------------------------------------ generation
    def build(self):
        rng = self.rng
        for i, (y, m) in enumerate(self.months):
            raise_factor = 1.04 if y >= 2026 else 1.0
            winter = m in (11, 12, 1, 2)
            holiday = m in (11, 12)

            # ---- chequing account: income and fixed bills
            for dd in (1, 15):
                self.add("chequing", date(y, m, dd), "Acme Corp Payroll", "Income",
                         "ACME CORP PAYROLL DEPOSIT", cents(1950 * raise_factor))
            self.add("chequing", date(y, m, 1), "Landlord Rent", "Housing", "RENT E-TRANSFER 4412",
                     -cents(1500 if y >= 2026 else 1450))
            hydro = 62 * (1.35 if winter else 1.0) * rng.uniform(0.94, 1.06)
            self.add("chequing", date(y, m, 12), "BC Hydro", "Utilities", "BC HYDRO BILL PAYMENT", -cents(hydro))
            self.add("chequing", date(y, m, 10), "Rogers", "Utilities", "ROGERS WIRELESS",
                     -cents(70 if i >= 14 else 65))
            self.add("chequing", date(y, m, 18), "Telus Internet", "Utilities", "TELUS INTERNET", -cents(75))
            if i <= 16:   # gym membership cancelled after May 2026
                self.add("chequing", date(y, m, 5), "GoodLife Fitness", "Health", "GOODLIFE FITNESS CLUB", -cents(49))
            self.add("chequing", date(y, m, 20), "ICBC Insurance", "Transport", "ICBC INSURANCE PREMIUM", -cents(124))

            # ---- credit card: subscriptions
            self.add("credit_card", date(y, m, 5), "Netflix", "Subscriptions", "NETFLIX.COM", -cents(18.99 if i >= 15 else 16.99))
            self.add("credit_card", date(y, m, 7), "Spotify", "Subscriptions", "SPOTIFY P3A12B", -cents(11.99))
            self.add("credit_card", date(y, m, 9), "Apple iCloud", "Subscriptions", "APPLE.COM/BILL ICLOUD", -cents(3.99))
            if i >= 13:   # new subscription from Feb 2026
                self.add("credit_card", date(y, m, 22), "Disney Plus", "Subscriptions", "DISNEY PLUS", -cents(11.99))
            self.add("credit_card", date(y, m, 2), "Compass Transit", "Transport", "COMPASS RELOAD", -cents(100))

            # ---- credit card: variable spending
            for _ in range(rng.randint(3, 5)):
                self.add("credit_card", self.day(y, m), "Safeway", "Groceries",
                         "SAFEWAY #1234 VANCOUVER BC", -cents(rng.uniform(35, 110)))
            for _ in range(rng.randint(1, 3)):
                self.add("credit_card", self.day(y, m), "Save-On-Foods", "Groceries",
                         "SAVE ON FOODS #6620", -cents(rng.uniform(25, 90)))
            self.add("credit_card", self.day(y, m), "Costco", "Groceries" if rng.random() > 0.12 else "Shopping",
                     "COSTCO WHOLESALE W123", -cents(rng.uniform(140, 260)))
            for _ in range(rng.randint(6, 11) + (3 if holiday else 0)):
                d = self.day(y, m)
                amt = -cents(rng.uniform(4.5, 9))
                self.add("credit_card", d, "Starbucks", "Dining", "STARBUCKS #9876", amt)
                if rng.random() < 0.08:        # a genuine identical second coffee the same day
                    self.add("credit_card", d, "Starbucks", "Dining", "STARBUCKS #9876", amt, {"legit_repeat"})
            for _ in range(rng.randint(1, 4) + (2 if holiday else 0)):
                self.add("credit_card", self.day(y, m), "DoorDash", "Dining", "DOORDASH*ORDER", -cents(rng.uniform(22, 48)))
            for _ in range(rng.randint(0, 3)):
                self.add("credit_card", self.day(y, m), "A&W", "Dining", "A&W #2210", -cents(rng.uniform(9, 16)))
            for _ in range(rng.randint(1, 2)):
                self.add("credit_card", self.day(y, m), "Shell", "Transport", "SHELL C12345", -cents(rng.uniform(45, 75)))
            for _ in range(rng.randint(0, 3)):
                self.add("credit_card", self.day(y, m), "Uber", "Transport", "UBER *TRIP", -cents(rng.uniform(12, 35)))
            for _ in range(rng.randint(0, 2)):
                self.add("credit_card", self.day(y, m), "Cineplex", "Entertainment", "CINEPLEX #4410", -cents(rng.uniform(14, 32)))
            for _ in range(rng.randint(0, 2)):
                self.add("credit_card", self.day(y, m), "Steam", "Entertainment", "STEAMGAMES.COM", -cents(rng.uniform(5, 40)))
            for _ in range(rng.randint(1, 2)):
                self.add("credit_card", self.day(y, m), "Shoppers Drug Mart",
                         "Health" if rng.random() > 0.35 else "Shopping", "SHOPPERS DRUG MART #22", -cents(rng.uniform(8, 60)))
            for _ in range(rng.randint(1, 3) + (3 if m == 12 else 0)):
                amt = cents(rng.uniform(18, 120))
                d = self.day(y, m, 1, 20)
                self.add("credit_card", d, "Amazon", "Shopping", "AMAZON.CA*MKTPLACE", -amt)
                if rng.random() < 0.06:        # refund a few days later
                    self.add("credit_card", d + timedelta(days=rng.randint(5, 12)), "Amazon", "Shopping",
                             "AMAZON.CA*RETURN", amt, {"refund"})
            if rng.random() < 0.5:
                self.add("credit_card", self.day(y, m), "Winners", "Shopping", "WINNERS #118", -cents(rng.uniform(25, 90)))
            if rng.random() < 0.25:
                self.add("credit_card", self.day(y, m), "IKEA", "Shopping", "IKEA VANCOUVER", -cents(rng.uniform(40, 220)))
            if rng.random() < 0.45:
                self.add("credit_card", self.day(y, m), "Canadian Tire", "Shopping", "CANADIAN TIRE #305", -cents(rng.uniform(15, 85)))
            if m == 7:                           # summer trip, every July
                self.add("credit_card", self.day(y, m, 3, 10), "Air Canada", "Travel", "AIR CANADA 0142", -cents(rng.uniform(420, 540)))
                self.add("credit_card", self.day(y, m, 14, 20), "Airbnb", "Travel", "AIRBNB * HM4821", -cents(rng.uniform(620, 780)))
            for name, cat in UNMAPPED_SHOPS:
                for _ in range(rng.choice([0, 0, 1, 1, 2])):
                    self.add("credit_card", self.day(y, m), name, cat, name, -cents(rng.uniform(8, 60)))

        # ---- planted one-off events
        for d, merchant, desc, cat, amt in ANOMALY_EVENTS:
            if (d.year, d.month) in self.months:
                self.add("credit_card", d, merchant, cat, desc, -cents(amt), {"anomaly"})

        # ---- monthly credit-card payment: chequing pays last month's card spend.
        # Recorded on BOTH accounts; it is a transfer, not spending (D09).
        by_month = {}
        for t in self.txns:
            if t.acct == "credit_card":
                by_month[(t.d.year, t.d.month)] = by_month.get((t.d.year, t.d.month), 0) + t.cents
        for (y, m) in self.months[1:]:
            py, pm = (y, m - 1) if m > 1 else (y - 1, 12)
            owed = -by_month.get((py, pm), 0)
            if owed > 0:
                d = date(y, m, 25)
                self.add("chequing", d, "Credit Card Payment", "Transfer", "VISA PAYMENT", -owed)
                self.add("credit_card", d, "Credit Card Payment", "Transfer", "PAYMENT RECEIVED - THANK YOU", owed)
        return self.txns


def finalize(txns: list[Txn], rng: random.Random):
    """Sort, add running balances, inject duplicates and corrupt rows."""
    files = {}
    for acct in ("chequing", "credit_card"):
        rows = sorted((t for t in txns if t.acct == acct), key=lambda t: (t.d, t.seq))
        bal = 400000 if acct == "chequing" else 0
        out = []
        for t in rows:
            bal += t.cents
            out.append({
                "date": t.d.isoformat(), "desc": t.desc, "amount": fmt_money(t.cents),
                "balance": fmt_money(bal), "truth_amount": t.cents, "merchant": t.merchant,
                "category": t.category, "dup": 0, "legit": int("legit_repeat" in t.tags),
                "corrupt": "", "event": "anomaly" if "anomaly" in t.tags else "",
            })
        # re-export duplicates: ~2% of rows appear twice, byte-for-byte identical
        n_dup = max(1, int(0.02 * len(out)))
        for idx in sorted(rng.sample(range(len(out)), n_dup), reverse=True):
            out[idx]["has_copy"] = True
            copy = dict(out[idx], dup=1)
            out.insert(idx + 1, copy)
        # corrupt ~1.2% of the genuine rows (never a duplicate copy)
        kinds = ["bad_date", "missing_description", "bad_amount"]
        # (a row that has a duplicate copy is never corrupted: the copy would then be
        # the only valid instance and the ground truth would be ambiguous)
        genuine = [r for r in out if not r["dup"] and not r["event"] and not r.get("has_copy")]
        k = 0
        for r in rng.sample(genuine, max(3, int(0.012 * len(genuine)))):
            kind = kinds[k % 3]
            k += 1
            r["corrupt"] = kind
            if kind == "bad_date":
                r["date"] = rng.choice(["2025-13-40", "2026-02-30", "31/02/2025"])
            elif kind == "missing_description":
                r["desc"] = ""
            else:
                r["amount"] = rng.choice(["N/A", "12,34", "--5.00", "7"])
        # harmless whitespace mess on ~2% of rows (must be cleaned, not rejected)
        for r in rng.sample(out, int(0.02 * len(out))):
            if not r["corrupt"] and r["desc"]:
                r["desc"] = "  " + r["desc"] + " "
        files[acct] = out
    return files


def write_outputs(files: dict, seed: int, months: int, raw_dir=RAW_DIR, gt_path=GROUND_TRUTH, meta_path=META_PATH):
    raw_dir.mkdir(parents=True, exist_ok=True)
    gt_rows = []
    for acct, rows in files.items():
        name = f"{acct}.csv"
        with open(raw_dir / name, "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh, lineterminator="\n")
            w.writerow(["Date", "Description", "Amount", "Balance"])
            for n, r in enumerate(rows, start=1):
                w.writerow([r["date"], r["desc"], r["amount"], r["balance"]])
                gt_rows.append([name, n, r["merchant"], r["category"], r["truth_amount"],
                                r["dup"], r["legit"], r["corrupt"], r["event"]])
    with open(gt_path, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(["file", "source_row", "true_merchant", "true_category", "true_amount_cents",
                    "is_reexport_duplicate", "is_legit_repeat", "corruption", "event"])
        w.writerows(gt_rows)
    meta = {"seed": seed, "months": months, "start": f"{START_YEAR}-{START_MONTH:02d}",
            "fixed_recurring_merchants": FIXED_RECURRING,
            "variable_recurring_merchants": VARIABLE_RECURRING,
            "anomaly_events": [{"date": d.isoformat(), "merchant": m, "category_true": c, "amount": a}
                               for d, m, _, c, a in ANOMALY_EVENTS]}
    meta_path.write_text(json.dumps(meta, indent=2), encoding="utf-8")
    return gt_rows


def generate(seed: int = 42, months: int = 24, raw_dir=RAW_DIR, gt_path=GROUND_TRUTH, meta_path=META_PATH):
    """Generate one dataset and write it to the given locations; returns the per-account rows."""
    txns = Builder(seed, months).build()
    files = finalize(txns, random.Random(seed + 1))
    write_outputs(files, seed, months, raw_dir, gt_path, meta_path)
    return files


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--months", type=int, default=24)
    args = ap.parse_args(argv)
    files = generate(args.seed, args.months)
    for acct, rows in files.items():
        print(f"{acct}.csv: {len(rows)} rows "
              f"({sum(r['dup'] for r in rows)} duplicates, {sum(bool(r['corrupt']) for r in rows)} corrupt, "
              f"{sum(r['legit'] for r in rows)} legit repeats)")
    print(f"ground truth: {sum(len(r) for r in files.values())} rows -> {GROUND_TRUTH.name}")


if __name__ == "__main__":
    main()
