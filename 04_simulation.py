"""
STEP 4 - Discrete-event simulation (SimPy): a "digital twin" of the loan process.

IDEA: (1) learn the process rules from the real log, (2) rebuild the process inside the
computer, (3) PROVE the copy behaves like reality (validation), (4) only then use the
copy to ask "what if we fixed rework?" without touching the real bank.

"Discrete-event" = time jumps from event to event (a step finishes, the next starts).
"""
import json
import os
import sqlite3

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import simpy
from scipy import stats

os.makedirs("results", exist_ok=True)
conn = sqlite3.connect("loans.db")
cs = pd.read_sql("SELECT * FROM case_summary", conn)
steps = pd.read_sql("SELECT * FROM event_steps WHERE next_activity IS NOT NULL", conn)
N_CASES, SIM_DAYS = len(cs), 365

# ------------------------------------------------ 1. LEARN PARAMETERS FROM REAL DATA
# (a) How long does each step take? Fit a lognormal (mean/std of log-hours) per step.
#     Some steps depend on a segment (channel or loan size); we found that in step 3.
SEGMENT_BY = {"Application Submitted": "channel", "Credit Check": "loan_size",
              "Underwriting Review": "loan_size"}
dur = {}
for (act, nxt), g in steps.groupby(["activity", "next_activity"]):
    seg = SEGMENT_BY.get(act)
    for key, gg in (g.groupby(seg) if seg else [(None, g)]):
        h = np.log(gg.hours_in_step.clip(lower=0.01))
        dur[(act, nxt, key)] = (h.mean(), h.std())


def draw_hours(rng, act, nxt, channel, size):
    seg = SEGMENT_BY.get(act)
    key = channel if seg == "channel" else size if seg == "loan_size" else None
    mu, sd = dur[(act, nxt, key)]
    return float(rng.lognormal(mu, sd))


# (b) How likely is rework at the first review? = observed rework rate per channel x size.
p1 = cs.groupby(["channel", "loan_size"]).has_rework.mean().to_dict()
# later loops: share of rework cases that loop again (pooled)
n1, n2, n3 = [(cs.rework_count >= k).sum() for k in (1, 2, 3)]
p_again = {1: n2 / n1, 2: n3 / n2}
# (c) chance the customer gives up after a request for info
reqs = (steps.activity == "Request Additional Info").sum()
p_withdraw = (steps.next_activity == "Application Withdrawn").sum() / reqs
# (d) approval chance given (large loan?, number of rework loops)
decided = cs[cs.outcome.isin(["Approved", "Rejected"])].copy()
decided["big"] = decided.loan_size.eq("Large")
decided["k"] = decided.rework_count.clip(upper=3)
decided["ok"] = (decided.outcome == "Approved").astype(float)
p_approve = decided.groupby(["big", "k"]).ok.mean().to_dict()
mix = cs.groupby(["channel", "loan_size"]).size() / len(cs)
arrival_rate = N_CASES / SIM_DAYS                      # cases per day

# ------------------------------------------------ 2. THE SIMULATION MODEL
def run_sim(seed, rework_mult=None, info_speedup=1.0):
    """Simulate one year of applications. Returns one row per case.
    rework_mult : dict channel -> multiplier on first-pass rework chance (the 'what if')
    info_speedup: multiplier on customer response time (0.67 = customers reply 33% faster)"""
    rng = np.random.default_rng(seed)
    env, out = simpy.Environment(), []
    seg_keys, seg_p = list(mix.index), mix.values

    def application(cid, channel, size):                 # one loan application = one process
        t0 = env.now
        yield env.timeout(draw_hours(rng, "Application Submitted", "Document Check", channel, size) / 24)
        yield env.timeout(draw_hours(rng, "Document Check", "Credit Check", channel, size) / 24)
        yield env.timeout(draw_hours(rng, "Credit Check", "Underwriting Review", channel, size) / 24)
        yield env.timeout(0)                             # arrive at underwriting
        pr = p1[(channel, size)] * (rework_mult or {}).get(channel, 1.0)
        k, withdrawn = 0, False
        while True:
            if k < 3 and rng.random() < (pr if k == 0 else p_again[k]):
                k += 1
                yield env.timeout(draw_hours(rng, "Underwriting Review", "Request Additional Info", channel, size) / 24)
                if rng.random() < p_withdraw:
                    yield env.timeout(draw_hours(rng, "Request Additional Info", "Application Withdrawn", channel, size) / 24)
                    withdrawn = True
                    break
                yield env.timeout(info_speedup * draw_hours(rng, "Request Additional Info", "Info Received", channel, size) / 24)
                yield env.timeout(draw_hours(rng, "Info Received", "Underwriting Review", channel, size) / 24)
            else:
                break
        if withdrawn:
            outcome = "Withdrawn"
        else:
            nxt_ok = rng.random() < p_approve[(size == "Large", min(k, 3))]
            outcome = "Approved" if nxt_ok else "Rejected"
            yield env.timeout(draw_hours(rng, "Underwriting Review", "Loan Approved", channel, size) / 24)
        out.append((outcome, env.now - t0, k))

    def arrivals():                                      # applications arrive randomly (Poisson)
        cid = 0
        while env.now < SIM_DAYS:
            yield env.timeout(rng.exponential(1 / arrival_rate))
            cid += 1
            ch, sz = seg_keys[rng.choice(len(seg_keys), p=seg_p)]
            env.process(application(cid, ch, sz))

    env.process(arrivals())
    env.run()                                            # run until every case has finished
    return pd.DataFrame(out, columns=["outcome", "cycle_days", "rework_count"])


# ------------------------------------------------ 3. VALIDATION: does the copy match reality?
# Compare against real cases that had time to finish (submitted >60 days before export).
real = cs[(cs.submit_ts < "2025-11-01") & (cs.outcome != "Open")]
sim = run_sim(seed=1)
q = [0.25, 0.5, 0.75, 0.9, 0.95]
val = pd.DataFrame({
    "metric": ["mean cycle days", "median", "75th pct", "90th pct", "95th pct", "approval rate", "rework share"],
    "real": [real.cycle_days.mean(), real.cycle_days.median(),
             real.cycle_days.quantile(.75), real.cycle_days.quantile(.9), real.cycle_days.quantile(.95),
             (real.outcome == "Approved").mean(), real.has_rework.mean()],
    "simulated": [sim.cycle_days.mean(), sim.cycle_days.median(), sim.cycle_days.quantile(.75),
                  sim.cycle_days.quantile(.9), sim.cycle_days.quantile(.95),
                  (sim.outcome == "Approved").mean(), (sim.rework_count > 0).mean()],
})
val["pct_diff"] = ((val.simulated - val.real) / val.real).round(4)
val[["real", "simulated"]] = val[["real", "simulated"]].round(3)
ks = stats.ks_2samp(real.cycle_days, sim.cycle_days)
val.to_csv("results/sim_validation.csv", index=False)

fig, ax = plt.subplots(figsize=(7, 4.2))
bins = np.linspace(0, 25, 51)
ax.hist(real.cycle_days, bins, density=True, alpha=.55, label="Real data")
ax.hist(sim.cycle_days, bins, density=True, alpha=.55, label="Simulation")
ax.set_xlabel("Days from application to decision"); ax.set_ylabel("Density")
ax.set_title("Validation: real vs simulated cycle time"); ax.legend(); ax.grid(alpha=.3)
fig.tight_layout(); fig.savefig("results/sim_validation.png", dpi=150)

# ------------------------------------------------ 4. WHAT-IF SCENARIOS (20 runs each)
SCENARIOS = {
    "Baseline (today)": dict(),
    "A: Broker document checklist (-50% broker rework)": dict(rework_mult={"Broker": 0.5}),
    "B: Faster customer replies (-33% wait for info)": dict(info_speedup=0.67),
    "A + B combined": dict(rework_mult={"Broker": 0.5}, info_speedup=0.67),
}
N_REPS = 20
rows = []
for name, kw in SCENARIOS.items():
    reps = [run_sim(seed=100 + r, **kw) for r in range(N_REPS)]
    mean_days = np.array([r.cycle_days.mean() for r in reps])
    p90 = np.array([r.cycle_days.quantile(.9) for r in reps])
    appr = np.array([(r.outcome == "Approved").mean() for r in reps])
    rows.append({"scenario": name, "mean_cycle_days": mean_days.mean(),
                 "ci95_low": mean_days.mean() - 1.96 * mean_days.std(ddof=1) / np.sqrt(N_REPS),
                 "ci95_high": mean_days.mean() + 1.96 * mean_days.std(ddof=1) / np.sqrt(N_REPS),
                 "p90_cycle_days": p90.mean(), "approval_rate": appr.mean()})
sc = pd.DataFrame(rows)
base = sc.loc[0]
sc["cycle_time_reduction_pct"] = ((base.mean_cycle_days - sc.mean_cycle_days) / base.mean_cycle_days).round(4)
sc["approval_rate_change_pts"] = ((sc.approval_rate - base.approval_rate) * 100).round(2)
sc = sc.round(3)
sc.to_csv("results/sim_scenarios.csv", index=False)

json.dump({"ks_statistic": float(ks.statistic), "ks_p": float(ks.pvalue), "n_reps": N_REPS,
           "params": {"p_withdraw_after_request": float(p_withdraw),
                      "p_again": {str(k): float(v) for k, v in p_again.items()}}},
          open("results/sim_summary.json", "w"), indent=2)
print(val.to_string(index=False)); print(f"\nKS D={ks.statistic:.4f}  p={ks.pvalue:.3f}\n")
print(sc.to_string(index=False))
