"""
STEP 3 - Process mining (pm4py) + survival analysis (lifelines).

PART A, PROCESS MINING: read the event log and discover the real process map,
the most common paths ("variants"), and the rework loop.
PART B, SURVIVAL ANALYSIS: measure how much rework slows down approval.
Results are saved into the results/ folder; step 5 turns them into Excel.
"""
import json
import os
import sqlite3
import warnings

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import pm4py
from lifelines import CoxPHFitter, KaplanMeierFitter
from lifelines.statistics import logrank_test

warnings.filterwarnings("ignore")
os.makedirs("results", exist_ok=True)
conn = sqlite3.connect("loans.db")
with open("02_sql_analysis.sql") as f:
    conn.executescript(f.read())

# ======================================================= PART A: PROCESS MINING
ev = pd.read_sql("SELECT case_id, activity, ts FROM events ORDER BY case_id, ts, event_id", conn)
ev.columns = ["case:concept:name", "concept:name", "time:timestamp"]
ev["time:timestamp"] = pd.to_datetime(ev["time:timestamp"])
ev["case:concept:name"] = ev["case:concept:name"].astype(str)

# 1) Process map = "directly-follows graph": how often does activity A go straight to B?
dfg, start_acts, end_acts = pm4py.discover_dfg(ev)
perf_dfg, _, _ = pm4py.discover_performance_dfg(ev)      # average time on each arrow (seconds)
edges = pd.DataFrame([{"from": a, "to": b, "count": n,
                       "avg_hours": round(float(perf_dfg[(a, b)]["mean"]) / 3600, 1)}
                      for (a, b), n in dfg.items()]).sort_values("count", ascending=False)
edges.to_csv("results/process_map_edges.csv", index=False)

# 2) Variants = distinct paths cases take. Few variants cover most cases.
variants = pm4py.get_variants(ev)
vtab = pd.DataFrame([{"path": " > ".join(v), "cases": n} for v, n in variants.items()])
vtab = vtab.sort_values("cases", ascending=False).reset_index(drop=True)
vtab["share"] = (vtab.cases / vtab.cases.sum()).round(4)
vtab["has_rework_loop"] = vtab.path.str.contains("Request Additional Info")
vtab.head(15).to_csv("results/top_variants.csv", index=False)

# 3) The rework loop: Underwriting -> Request Info -> Info Received -> Underwriting
case_summary = pd.read_sql("SELECT * FROM case_summary", conn)
loop_cases = int(case_summary.has_rework.sum())
loop_stats = {
    "total_cases": len(case_summary),
    "rework_cases": loop_cases,
    "rework_share": round(loop_cases / len(case_summary), 4),
    "distinct_variants": len(vtab),
    "top10_variants_coverage": round(float(vtab.share.head(10).sum()), 4),
}

# ======================================================= PART B: SURVIVAL ANALYSIS
# Survival analysis answers "how long until something happens?" while correctly handling cases
# where we never SEE it happen ("censored"): still open at export date, rejected, withdrawn.
# Here: duration = days from submission to end; event = 1 if the loan was APPROVED.
# (Rejected / withdrawn / open are treated as censored. A simplification, see README.)
df = case_summary.copy()
df["event"] = (df.outcome == "Approved").astype(int)
df["duration"] = df.cycle_days.clip(lower=0.01)

kmf = KaplanMeierFitter()
fig, ax = plt.subplots(figsize=(7, 4.5))
km_rows, medians = [], {}
for label, g in df.groupby("has_rework"):
    name = "With rework" if label else "No rework"
    kmf.fit(g.duration, g.event, label=name)
    kmf.plot_survival_function(ax=ax, ci_show=True)
    medians[name] = round(float(kmf.median_survival_time_), 2)
    sf = kmf.survival_function_
    for day in [1, 2, 3, 5, 7, 10, 14, 21]:
        p = float(sf[name][sf.index <= day].iloc[-1])
        km_rows.append({"group": name, "day": day, "share_still_waiting": round(p, 3),
                        "share_approved_by_day": round(1 - p, 3)})
ax.set_xlabel("Days since application"); ax.set_ylabel("Share of applications not yet approved")
ax.set_title("Kaplan-Meier: time to approval, with vs. without rework"); ax.set_xlim(0, 25)
ax.grid(alpha=.3); fig.tight_layout(); fig.savefig("results/km_curve.png", dpi=150)
pd.DataFrame(km_rows).to_csv("results/km_table.csv", index=False)

a, b = df[df.has_rework == 1], df[df.has_rework == 0]
lr = logrank_test(a.duration, b.duration, a.event, b.event)

# Cox model: effect of rework on the "approval rate over time", holding channel and amount fixed.
cx = df[["duration", "event", "rework_count", "channel", "loan_amount"]].copy()
cx["log_amount"] = np.log(cx.loan_amount)
cx = pd.get_dummies(cx, columns=["channel"], drop_first=True, dtype=float).drop(columns="loan_amount")
cph = CoxPHFitter().fit(cx, "duration", "event")
cox = cph.summary[["coef", "exp(coef)", "exp(coef) lower 95%", "exp(coef) upper 95%", "p"]].round(4)
cox.columns = ["coef", "hazard_ratio", "hr_lower95", "hr_upper95", "p_value"]
cox.index.name = "variable"
cox.to_csv("results/cox_model.csv")

# Plain-language approval likelihood by number of rework loops (finished cases only)
done = df[df.outcome != "Open"]
appr = done.groupby("rework_count").agg(cases=("case_id", "count"),
        approval_rate=("event", "mean"), avg_days=("cycle_days", "mean")).round(3).reset_index()
appr.to_csv("results/approval_by_rework.csv", index=False)

seg = pd.read_sql("SELECT * FROM rework_by_segment ORDER BY rework_rank", conn)
seg.to_csv("results/rework_by_segment.csv", index=False)
pd.read_sql("SELECT * FROM stage_durations", conn).to_csv("results/stage_durations.csv", index=False)

summary = {**loop_stats, "km_median_days_to_approval": medians,
           "logrank_p": float(lr.p_value),
           "rework_hazard_ratio": float(cox.loc["rework_count", "hazard_ratio"])}
json.dump(summary, open("results/summary.json", "w"), indent=2)

print(json.dumps(summary, indent=2))
print("\nTop variants:\n", vtab.head(6)[["path", "cases"]].to_string(index=False))
print("\nCox model:\n", cox)
print("\nApproval by rework count:\n", appr)
