"""
STEP 5 - Auto-generate the Excel workbook for stakeholders from everything in results/.
Run this last; re-running it rebuilds the report from fresh results.
"""
import json

import pandas as pd
from openpyxl import Workbook
from openpyxl.drawing.image import Image
from openpyxl.formatting.rule import ColorScaleRule, DataBarRule
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

R = "results/"
OUT = "Loan_Process_Report.xlsx"
FONT = "Arial"
base, bold = Font(name=FONT, size=10), Font(name=FONT, size=10, bold=True)
blue = Font(name=FONT, size=10, color="0000FF")             # hardcoded model outputs
green = Font(name=FONT, size=10, color="008000")            # links to other sheets
white = Font(name=FONT, size=10, bold=True, color="FFFFFF")
HEAD = PatternFill("solid", fgColor="1F3864")
thin = Side(style="thin", color="BFBFBF"); BOX = Border(left=thin, right=thin, top=thin, bottom=thin)
PCT, NUM1 = "0.0%", "#,##0.0"

S = json.load(open(R + "summary.json"))
SIM = json.load(open(R + "sim_summary.json"))
wb = Workbook()


def put_table(ws, df, r0=1, c0=1, fmts=None, widths=None):
    """Write df with a styled header at (r0, c0). Returns (first_data_row, last_data_row)."""
    for j, col in enumerate(df.columns):
        c = ws.cell(r0, c0 + j, col); c.font, c.fill, c.border = white, HEAD, BOX
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        ws.column_dimensions[get_column_letter(c0 + j)].width = (widths or {}).get(col, 15)
    for i, row in enumerate(df.itertuples(index=False), r0 + 1):
        for j, v in enumerate(row):
            c = ws.cell(i, c0 + j, v); c.font, c.border = base, BOX
            if fmts and df.columns[j] in fmts: c.number_format = fmts[df.columns[j]]
    return r0 + 1, r0 + len(df)


def title(ws, text, sub=None):
    ws["A1"] = text; ws["A1"].font = Font(name=FONT, size=14, bold=True)
    if sub: ws["A2"] = sub; ws["A2"].font = Font(name=FONT, size=9, italic=True, color="7F7F7F")


# ---------------------------------------------------------------- Rework by Segment
seg = pd.read_csv(R + "rework_by_segment.csv")
ws_seg = wb.active; ws_seg.title = "Rework by Segment"
title(ws_seg, "Rework by channel and loan size", "Rework = underwriters asked the customer for more information and re-reviewed")
seg_show = seg[["channel", "loan_size", "cases", "rework_cases"]].copy()
seg_show["rework_rate"] = None; seg_show["avg_cycle_days"] = seg.avg_cycle_days
seg_show["approval_rate"] = seg.approval_rate; seg_show["rework_rank"] = None
f, l = put_table(ws_seg, seg_show, r0=4, fmts={"avg_cycle_days": NUM1, "approval_rate": PCT, "rework_rate": PCT, "cases": "#,##0", "rework_cases": "#,##0"})
for r in range(f, l + 1):
    ws_seg[f"E{r}"] = f"=D{r}/C{r}"; ws_seg[f"E{r}"].number_format = PCT
    ws_seg[f"H{r}"] = f"=RANK(E{r},$E${f}:$E${l})"
    for col in "EH": ws_seg[f"{col}{r}"].font, ws_seg[f"{col}{r}"].border = base, BOX
tr = l + 1
ws_seg[f"A{tr}"] = "Total"
for col in "CD": ws_seg[f"{col}{tr}"] = f"=SUM({col}{f}:{col}{l})"; ws_seg[f"{col}{tr}"].number_format = "#,##0"
ws_seg[f"E{tr}"] = f"=D{tr}/C{tr}"; ws_seg[f"E{tr}"].number_format = PCT
for col in "ABCDE": ws_seg[f"{col}{tr}"].font = bold
ws_seg.conditional_formatting.add(f"E{f}:E{l}", ColorScaleRule(start_type="min", start_color="C6E0B4", mid_type="percentile", mid_value=50, mid_color="FFE699", end_type="max", end_color="F8CBAD"))
SEG_TOTAL, SEG_RATE = f"'Rework by Segment'!C{tr}", f"'Rework by Segment'!E{tr}"

# ---------------------------------------------------------------- Process Map
edges = pd.read_csv(R + "process_map_edges.csv")
ws_map = wb.create_sheet("Process Map")
title(ws_map, "Discovered process map (directly-follows graph)", "Each row is an arrow: how many times activity A was immediately followed by B, and the average time it took")
f, l = put_table(ws_map, edges, r0=4, fmts={"count": "#,##0", "avg_hours": NUM1}, widths={"from": 26, "to": 26})
ws_map.conditional_formatting.add(f"C{f}:C{l}", DataBarRule(start_type="num", start_value=0, end_type="max", color="5B9BD5"))

# ---------------------------------------------------------------- Variants
var = pd.read_csv(R + "top_variants.csv")
ws_var = wb.create_sheet("Variants")
title(ws_var, "Most common paths through the process", "Each distinct sequence of activities is a 'variant'")
var_show = var[["path", "cases", "has_rework_loop"]].copy(); var_show["share_of_all_cases"] = None
f, l = put_table(ws_var, var_show, r0=4, fmts={"cases": "#,##0"}, widths={"path": 120, "cases": 10, "has_rework_loop": 14, "share_of_all_cases": 14})
for r in range(f, l + 1):
    ws_var[f"D{r}"] = f"=B{r}/{SEG_TOTAL}"; ws_var[f"D{r}"].number_format = PCT; ws_var[f"D{r}"].font = green; ws_var[f"D{r}"].border = BOX
    if ws_var[f"C{r}"].value is True: ws_var[f"C{r}"].fill = PatternFill("solid", fgColor="F8CBAD")

# ---------------------------------------------------------------- Survival
ws_sv = wb.create_sheet("Survival Analysis")
title(ws_sv, "Survival analysis: how rework affects time to approval", "Kaplan-Meier curves and Cox proportional-hazards model (lifelines)")
ws_sv["A4"] = "Key model outputs"; ws_sv["A4"].font = bold
key = [("Median days to approval, no rework", S["km_median_days_to_approval"]["No rework"], NUM1),
       ("Median days to approval, with rework", S["km_median_days_to_approval"]["With rework"], NUM1),
       ("Cox hazard ratio per rework loop", S["rework_hazard_ratio"], "0.000"),
       ("Log-rank test p-value (with vs. without rework)", S["logrank_p"], "0.0000")]
for i, (k, v, fm) in enumerate(key, 5):
    ws_sv.cell(i, 1, k).font = base; c = ws_sv.cell(i, 2, v); c.font, c.number_format = blue, fm
ws_sv["C5"] = "Blue = values produced by the Python model (hardcoded)"; ws_sv["C5"].font = Font(name=FONT, size=9, italic=True, color="7F7F7F")
ws_sv["A9"] = "Extra days with rework"; ws_sv["B9"] = "=B6-B5"; ws_sv["B9"].number_format = NUM1
ws_sv["A9"].font = ws_sv["B9"].font = base
ws_sv["A10"] = "Approval rate drop per rework loop"; ws_sv["A10"].font = base
appr = pd.read_csv(R + "approval_by_rework.csv")
ws_sv["A12"] = "Approval likelihood by number of rework loops (finished cases)"; ws_sv["A12"].font = bold
f, l = put_table(ws_sv, appr, r0=13, fmts={"approval_rate": PCT, "avg_days": NUM1, "cases": "#,##0"}, widths={})
ws_sv["B10"] = f"=C{f}-C{f + 1}"; ws_sv["B10"].number_format = PCT; ws_sv["B10"].font = base
ws_sv["A10"].value = "Approval-rate drop, 0 -> 1 rework loop"
cox = pd.read_csv(R + "cox_model.csv")
ws_sv[f"A{l + 2}"] = "Cox model (hazard ratio < 1 means approval happens more slowly)"; ws_sv[f"A{l + 2}"].font = bold
put_table(ws_sv, cox, r0=l + 3, fmts={c: "0.000" for c in cox.columns[1:]}, widths={"variable": 44})
ws_sv.column_dimensions["A"].width = 52
img = Image(R + "km_curve.png"); img.width, img.height = 560, 360; ws_sv.add_image(img, "H4")
km = pd.read_csv(R + "km_table.csv")
r_km = l + 3 + len(cox) + 3
ws_sv[f"A{r_km - 1}"] = "Kaplan-Meier: share of applications approved by day X"; ws_sv[f"A{r_km - 1}"].font = bold
put_table(ws_sv, km, r0=r_km, fmts={"share_still_waiting": PCT, "share_approved_by_day": PCT})

# ---------------------------------------------------------------- Simulation
ws_sim = wb.create_sheet("Simulation")
title(ws_sim, "Discrete-event simulation (SimPy): validation and what-if scenarios")
val = pd.read_csv(R + "sim_validation.csv")
ws_sim["A3"] = "1) Validation: does the simulation reproduce reality?"; ws_sim["A3"].font = bold
val_show = val[["metric", "real", "simulated"]].copy(); val_show["pct_diff"] = None
f, l = put_table(ws_sim, val_show, r0=4, fmts={"real": "0.000", "simulated": "0.000"}, widths={"metric": 50, "real": 14, "simulated": 14, "pct_diff": 14})
for r in range(f, l + 1):
    ws_sim[f"D{r}"] = f"=(C{r}-B{r})/B{r}"; ws_sim[f"D{r}"].number_format = "0.0%"; ws_sim[f"D{r}"].font, ws_sim[f"D{r}"].border = base, BOX
ws_sim[f"A{l + 1}"] = f"Two-sample KS test on cycle times: D = {SIM['ks_statistic']:.3f}, p = {SIM['ks_p']:.2f} (p > 0.05: no detectable difference)"
ws_sim[f"A{l + 1}"].font = Font(name=FONT, size=9, italic=True)
sc = pd.read_csv(R + "sim_scenarios.csv")
r_sc = l + 4
ws_sim[f"A{r_sc - 1}"] = f"2) What-if scenarios ({SIM['n_reps']} simulated years each)"; ws_sim[f"A{r_sc - 1}"].font = bold
sc_show = sc[["scenario", "mean_cycle_days", "ci95_low", "ci95_high", "p90_cycle_days", "approval_rate"]].copy()
sc_show["cycle_time_reduction"] = None; sc_show["days_saved_per_case"] = None
f2, l2 = put_table(ws_sim, sc_show, r0=r_sc, fmts={"mean_cycle_days": "0.00", "ci95_low": "0.00", "ci95_high": "0.00", "p90_cycle_days": "0.00", "approval_rate": PCT},
                   widths={"mean_cycle_days": 14, "ci95_low": 12, "ci95_high": 12, "p90_cycle_days": 14, "approval_rate": 14, "cycle_time_reduction": 16, "days_saved_per_case": 16})
for r in range(f2, l2 + 1):
    ws_sim[f"G{r}"] = f"=($B${f2}-B{r})/$B${f2}"; ws_sim[f"G{r}"].number_format = PCT
    ws_sim[f"H{r}"] = f"=$B${f2}-B{r}"; ws_sim[f"H{r}"].number_format = "0.00"
    for col in "GH": ws_sim[f"{col}{r}"].font, ws_sim[f"{col}{r}"].border = base, BOX
ws_sim.column_dimensions["A"].width = 52
img2 = Image(R + "sim_validation.png"); img2.width, img2.height = 560, 340; ws_sim.add_image(img2, f"A{l2 + 3}")
SIM_BASE, SIM_BEST = f"Simulation!B{f2}", f"MAX(Simulation!G{f2}:G{l2})"

# ---------------------------------------------------------------- Summary (first sheet)
ws = wb.create_sheet("Summary", 0)
title(ws, "Loan Application Process Intelligence & Optimization", "Auto-generated from the event log (13,000 applications, synthetic data). Green = linked from other sheets, blue = model outputs.")
rows = [("Applications analysed", f"={SEG_TOTAL}", "#,##0", green),
        ("Share of applications with rework", f"={SEG_RATE}", PCT, green),
        ("Median days to approval, no rework", "='Survival Analysis'!B5", NUM1, green),
        ("Median days to approval, with rework", "='Survival Analysis'!B6", NUM1, green),
        ("Cox hazard ratio per rework loop", "='Survival Analysis'!B7", "0.000", green),
        ("Simulated mean cycle time today (days)", f"={SIM_BASE}", "0.00", green),
        ("Best scenario: cycle-time reduction", f"={SIM_BEST}", PCT, green)]
ws["A4"], ws["B4"] = "Key numbers", None; ws["A4"].font = bold
for i, (k, v, fm, ft) in enumerate(rows, 5):
    ws.cell(i, 1, k).font = base; c = ws.cell(i, 2, v); c.number_format, c.font = fm, ft
ws["A13"] = "Findings"; ws["A13"].font = bold
worst = seg.iloc[0]
findings = [
    f"1. About {S['rework_share']:.0%} of applications go through at least one rework loop (request more info > wait for customer > re-review).",
    f"2. Rework is concentrated: {worst.channel} / {worst.loan_size} loans have the highest rework rate ({worst.rework_rate:.0%}).",
    f"3. Rework costs time: median time to approval rises from {S['km_median_days_to_approval']['No rework']:.1f} to {S['km_median_days_to_approval']['With rework']:.1f} days, and each loop also lowers approval odds.",
    f"4. Validated simulation: a Broker document checklist cuts mean cycle time by {sc.cycle_time_reduction_pct[1]:.1%}; faster customer replies by {sc.cycle_time_reduction_pct[2]:.1%}; both together by {sc.cycle_time_reduction_pct[3]:.1%}.",
]
for i, t in enumerate(findings, 14): ws.cell(i, 1, t).font = base
ws.column_dimensions["A"].width = 52; ws.column_dimensions["B"].width = 16

# ---------------------------------------------------------------- Notes
wn = wb.create_sheet("Notes")
notes = [("Method and assumptions", None),
         ("Data", "Synthetic event log generated by 01_generate_event_log.py (seed 7): 13,000 cases, 2025."),
         ("Export cut-off", "Events after 2025-12-31 are not visible; unfinished cases are 'Open' (censored in survival analysis)."),
         ("Survival event", "Event = loan approved. Rejected, withdrawn and open cases are treated as censored (simplification; a competing-risks model is more rigorous)."),
         ("Cox covariate", "rework_count is a case-level attribute known only after the fact (immortal-time bias is possible); time-varying covariates would be stricter."),
         ("Simulation", "Step durations are lognormal fits per step (by channel or loan size where it matters). No staff-capacity limits, so no queueing delay is modelled."),
         ("Scenario A", "Broker first-review rework probability multiplied by 0.5."),
         ("Scenario B", "Customer response time (Request Additional Info > Info Received) multiplied by 0.67."),
         ("Validation set", "Real cases submitted before 2025-11-01 and not open, so they had time to finish.")]
for i, (a, b) in enumerate(notes, 1):
    wn.cell(i, 1, a).font = bold
    if b: wn.cell(i, 2, b).font = base
wn.column_dimensions["A"].width = 22; wn.column_dimensions["B"].width = 140

wb.save(OUT); print("Saved", OUT)
