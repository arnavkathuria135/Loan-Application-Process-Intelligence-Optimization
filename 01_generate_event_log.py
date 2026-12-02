"""
STEP 1 - Create a fake "event log" of 13,000 loan applications in SQLite.

WHAT IS AN EVENT LOG?
Every time something happens to a loan application, a system writes one row:
    (case_id, activity, timestamp)
e.g. (Case 17, "Credit Check", 2025-03-04 11:20). All rows for one case, sorted
by time, tell the "life story" of that application. Process mining reads these
life stories to discover how the process REALLY works.

WHY FAKE DATA? Real bank logs are confidential. We simulate one and plant
patterns for the analysis to find. The planted story:
  * "Rework" = underwriters ask the customer for more documents, then redo the
    review. Rework is more likely for Broker applications and big loans.
  * Rework makes cases slower AND less likely to be approved.
"""
import random
import sqlite3
from datetime import datetime, timedelta

import numpy as np

random.seed(7)
rng = np.random.default_rng(7)
DB = "loans.db"
N_CASES = 13_000
START = datetime(2025, 1, 1)
CUTOFF = datetime(2025, 12, 31, 23, 59)   # data export date: later events are not visible

CHANNELS = ["Online", "Branch", "Broker"]
CHANNEL_P = [0.45, 0.30, 0.25]

# median hours for each step, by channel (lognormal spread = sigma)
INTAKE_MEDIAN = {"Online": 4, "Branch": 20, "Broker": 14}   # Submitted -> Document Check
SIGMA = 0.6


def lognorm(median_hours, sigma=SIGMA):
    """Random positive duration (hours) that is usually near the median, sometimes much longer."""
    return float(rng.lognormal(np.log(median_hours), sigma))


def loan_size(amount):
    return "Small" if amount < 10_000 else ("Medium" if amount < 50_000 else "Large")


conn = sqlite3.connect(DB)
conn.executescript("""
DROP TABLE IF EXISTS cases; DROP TABLE IF EXISTS events;
CREATE TABLE cases  (case_id INTEGER PRIMARY KEY, channel TEXT, loan_amount REAL,
                     loan_size TEXT, submit_ts TEXT);
CREATE TABLE events (event_id INTEGER PRIMARY KEY AUTOINCREMENT, case_id INTEGER,
                     activity TEXT, ts TEXT);
""")

case_rows, event_rows = [], []

for cid in range(1, N_CASES + 1):
    channel = random.choices(CHANNELS, CHANNEL_P)[0]
    amount = round(float(min(rng.lognormal(np.log(15_000), 0.9), 400_000)), 2)
    size = loan_size(amount)
    t = START + timedelta(days=random.uniform(0, 365), hours=0)
    t = t.replace(hour=random.randint(8, 17), minute=random.randint(0, 59), second=0, microsecond=0)
    case_rows.append((cid, channel, amount, size, t.isoformat(sep=" ")))

    log = [("Application Submitted", t)]

    def step(activity, hours):
        global_t = log[-1][1] + timedelta(hours=hours)
        log.append((activity, global_t))

    step("Document Check", lognorm(INTAKE_MEDIAN[channel]))
    step("Credit Check", lognorm(10))
    step("Underwriting Review", lognorm(20 * (1.5 if size == "Large" else 1.0)))

    # ---- underwriting loop: each pass may trigger REWORK (request more info) ----
    p_rework = 0.10 + {"Online": 0.0, "Branch": 0.03, "Broker": 0.14}[channel] \
                    + {"Small": 0.0, "Medium": 0.04, "Large": 0.12}[size]
    rework_count, withdrawn = 0, False
    while True:
        review_hours = lognorm({"Small": 20, "Medium": 30, "Large": 54}[size])
        if rework_count < 3 and random.random() < p_rework * (0.5 ** rework_count):
            rework_count += 1
            step("Request Additional Info", review_hours)
            if random.random() < 0.07:                      # customer gives up
                step("Application Withdrawn", lognorm(96, 0.5))
                withdrawn = True
                break
            step("Info Received", lognorm(72, 0.7))         # customers are slow
            step("Underwriting Review", lognorm(8))
        else:
            break

    if not withdrawn:
        p_approve = 0.80 - 0.09 * rework_count - (0.05 if size == "Large" else 0.0)
        if random.random() < p_approve:
            step("Loan Approved", review_hours)
            step("Loan Disbursed", lognorm(24))
        else:
            step("Loan Rejected", review_hours)

    for activity, ts in log:
        if ts <= CUTOFF:                                    # drop events after export date
            event_rows.append((cid, activity, ts.replace(microsecond=0).isoformat(sep=" ")))

conn.executemany("INSERT INTO cases VALUES (?,?,?,?,?)", case_rows)
conn.executemany("INSERT INTO events (case_id, activity, ts) VALUES (?,?,?)", event_rows)
conn.commit()
print(f"cases: {N_CASES:,}   events: {len(event_rows):,}")
conn.close()
